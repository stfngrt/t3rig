"""Serves the pages here and at the network address, until t3rig is told to stop."""

import asyncio
import ipaddress
import logging
import os
import socket
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext, suppress
from contextvars import ContextVar
from pathlib import Path
from time import monotonic, sleep
from types import FrameType
from typing import Any

import uvicorn
from fastapi import FastAPI

from t3rig.pages.app import create_app
from t3rig.pages.guard import HOST, LOCAL
from t3rig.pages.page import BoardServer
from t3rig.store.state import save_state
from t3rig.t3.threads import T3Code, TaskError
from t3rig.work.scheduler import Scheduler

RETRY_SECONDS = 10  # Until the network address is tried again.
# What a stop waits for, one after the other: work that's under way (see `CHANGE_SECONDS` in
# page.py), open requests at the network address, and those at the local one. Together that's less
# than the 90 seconds after which systemd kills t3rig.
CUT_SECONDS = 5  # For the requests at each address, such as from a phone that's gone.
SLOW_SECONDS = 10  # After this long, the log says what a stop waits for.
LAST_SECONDS = 80  # Then t3rig ends whatever still runs.
# The address of the server that's shutting down, for what uvicorn logs meanwhile.
CLOSING: ContextVar[tuple[str, int] | None] = ContextVar("closing", default=None)


def listen(port: int) -> socket.socket:
    """Take the local address before any work starts, so a busy port can't strand a claimed card."""
    try:
        return socket.create_server((HOST, port))
    except OSError as error:
        raise TaskError(f"can't serve the page on {HOST}:{port}: {error}; try --port") from error


def plain_ip(address: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """An IPv4 address that's written as an IPv6 one is still the same."""
    found = ipaddress.ip_address(address)
    return getattr(found, "ipv4_mapped", None) or found


def network_host(host: str) -> str | None:
    """The address to serve on beside the local one, as a browser writes it, or None if that's the
    same. Asks no name server, so a name can still turn out to be wrong: see `addresses`."""
    numeric = ""
    with suppress(OSError, UnicodeError):  # A name, such as a machine's .local name.
        flags = socket.AI_NUMERICHOST  # Reads "0" as the system does, which is 0.0.0.0.
        numeric = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM, flags=flags)[0][4][0]
    if not host or (numeric and plain_ip(numeric).is_unspecified):
        # The Host check needs the one address the page is reached at.
        raise TaskError(f"--host {host!r}: give the one address to serve on, such as 192.0.2.10")
    name = str(plain_ip(numeric)) if numeric else host.lower()
    return None if name in (HOST, "localhost") else name


def addresses(host: str, port: int) -> list[tuple[int, Any]]:
    """What to serve on for the network address, each with its family. A name can stand for several,
    and the other device picks one, so all of them count. Raises OSError or ValueError if there's
    none that another device can reach."""
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    every = list(dict.fromkeys((family, address) for family, *_, address in found))
    if any(plain_ip(address[0]).is_unspecified for _, address in every):
        raise OSError("the name stands for every address of this computer")
    with suppress(ValueError):
        ipaddress.ip_address(host)
        return every  # Not a name, so it's what was asked for, such as 127.0.0.2 for a try-out.
    usable = [x for x in every if not plain_ip(x[1][0]).is_loopback]
    if not usable:
        only = ", ".join(address[0] for _, address in every)
        raise OSError(f"the name stands only for {only}, which no other device can reach")
    return usable


def page_file(state: Path) -> Path:
    """What `t3rig pair` has to know of the running t3rig: its network address, if it has one."""
    return state.with_suffix(".page.json")


class _Server(uvicorn.Server):
    """Closes what a stop cut off. Otherwise a request that uvicorn cancelled would still try to
    send its error to a browser that doesn't read, and Python would wait for that."""

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        if sockets:
            CLOSING.set(sockets[0].getsockname()[:2])
        await super().shutdown(sockets)
        for connection in list(self.server_state.connections):
            connection.transport.abort()


class _Beside(_Server):
    """Serves the same app at one more address. `_Uvicorn` has the app's start and end, and the
    signals."""

    def capture_signals(self) -> AbstractContextManager[None]:
        return nullcontext()


class _Network:
    """Serves the app at the network address, once it's there."""

    def __init__(self, server: BoardServer, app: FastAPI, host: str, port: int) -> None:
        self.server, self.app, self.host, self.port = server, app, host, port
        shown = f"[{host}]" if ":" in host else host
        self.address = f"http://{shown}:{port}/"
        self.serving: dict[Any, tuple[_Beside, asyncio.Task[None]]] = {}
        self.said: set[str] = set()  # Each problem is said once.
        self.looking: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.looking = asyncio.create_task(self.look())

    async def look(self) -> None:
        """Take each address as soon as it's there. A name can stand for more of them later, such as
        when the network comes up in steps, so it's looked up for as long as t3rig runs."""
        while True:
            try:
                wanted = await asyncio.to_thread(addresses, self.host, self.port)
            except (OSError, ValueError) as error:
                wanted = []
                if not self.serving:  # A name can fail for a moment later.
                    self.say(self.address, error)
            new = [x for x in wanted if x[1] not in self.serving and self.take(*x)]
            if new:
                self.tell_where([address[0] for _, address in new])
                if new == wanted and new[0][1][0] == self.host:
                    return  # The one address, not a name.
            await asyncio.sleep(RETRY_SECONDS)

    def take(self, family: int, address: Any) -> bool:
        try:
            sock = socket.create_server(address, family=family)
        except OSError as error:
            self.say(f"{address[0]}, port {self.port},", error)
            return False
        config = _config(self.app, lifespan="off")
        beside = _Beside(config)
        self.serving[address] = beside, asyncio.create_task(beside.serve(sockets=[sock]))
        return True

    def say(self, where: str, error: Exception) -> None:
        if where not in self.said:
            self.server.log(f"Can't serve the pages at {where} yet, will keep trying: {error}")
            self.said.add(where)

    def tell_where(self, new: list[str]) -> None:
        local = self.host in LOCAL
        named = "" if new == [self.host] else f" (on {', '.join(new)})"
        self.server.log(f"Pages{'' if local else ' for paired devices'}: {self.address}{named}")
        if not local:
            self.tell(there=True)

    def tell(self, there: bool) -> None:
        about = {"pid": os.getpid(), "address": self.address, "there": there}
        with suppress(OSError):  # Only `t3rig pair` needs it.
            save_state(page_file(self.server.scheduler.path), about)

    def stop(self, force: bool = False) -> None:
        """Safe from a signal handler."""
        for beside, _ in list(self.serving.values()):
            beside.should_exit, beside.force_exit = True, beside.force_exit or force

    async def stopped(self) -> None:
        if self.looking:
            self.looking.cancel()
            await asyncio.gather(self.looking, return_exceptions=True)
        self.stop()
        await asyncio.gather(*(task for _, task in self.serving.values()), return_exceptions=True)


def _config(app: FastAPI, **more: Any) -> uvicorn.Config:
    # Nothing here is behind a proxy, so its headers count for nothing.
    more |= {"proxy_headers": False, "timeout_graceful_shutdown": CUT_SECONDS}
    return uvicorn.Config(app, log_level="warning", **more)


class _Uvicorn(_Server):
    """Stops `board` on Ctrl-C or SIGTERM, and then waits for what's under way. `network` starts and
    stops with it. A second Ctrl-C ends the waiting."""

    def __init__(self, app: FastAPI, board: BoardServer, network: _Network | None = None) -> None:
        super().__init__(_config(app))
        self.board, self.network = board, network

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self.board.stop()
        super().handle_exit(sig, frame)
        if self.network and self.force_exit:
            self.network.stop(force=True)

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets)
        if self.network and self.started:
            self.network.start()

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        began = monotonic()
        while not self.force_exit and any(
            monotonic() - began < seconds for _, seconds, _ in list(self.board.work.values())
        ):
            await asyncio.sleep(0.1)
        if self.network:
            await self.network.stopped()
        await super().shutdown(sockets)


def cut_offs(board: BoardServer) -> Callable[[logging.LogRecord], bool]:
    """A log filter for uvicorn: requests that a stop cuts off are one plain line in t3rig's log,
    instead of a long Python error for each."""

    def keep(record: logging.LogRecord) -> bool:
        if "timeout graceful shutdown exceeded" in str(record.msg):
            what = board.waiting(CLOSING.get()) or "a browser that doesn't read its answer"
            board.log(f"Cut off after {CUT_SECONDS} seconds, to stop: {what}")
            return False
        error = record.exc_info[1] if record.exc_info else None
        return not (board.closing and isinstance(error, asyncio.CancelledError))

    return keep


def see_to_stop(board: BoardServer, over: threading.Event) -> None:
    """Once t3rig was told to stop, say what a slow stop waits for, and end t3rig in any case.
    Blocking: run it in a thread of its own, so nothing else can hold it up. `over` is set once the
    pages are closed. Threads can still be at work then, which Python waits for after Ctrl-C."""
    board.scheduler.stopping.wait()
    began = monotonic()
    for seconds in (SLOW_SECONDS, LAST_SECONDS):
        while monotonic() - began < seconds:
            if over.is_set() and not board.work:
                return
            sleep(0.05)
        what = board.waiting() or "the pages to close"
        if seconds == SLOW_SECONDS:
            board.log(f"Still stopping after {seconds} seconds. It waits for: {what}")
    board.log(f"Ended after {seconds} seconds, without waiting any longer for: {what}")
    os._exit(143)  # As after SIGTERM.


def serve(scheduler: Scheduler, interval: float, host: str, port: int) -> None:
    """Run the scheduler and its page in the foreground until Ctrl-C."""
    other = network_host(host)
    with listen(port) as sock:
        port = sock.getsockname()[1]
        server = BoardServer(scheduler, interval, T3Code())
        print(f"Pages: http://{HOST}:{port}/", flush=True)
        app = create_app(server, other)
        network = _Network(server, app, other, port) if other else None
        if network and other not in LOCAL:
            server.network = network.address
            network.tell(there=False)
        else:
            page_file(scheduler.path).unlink(missing_ok=True)
        over, uvicorn_log = threading.Event(), logging.getLogger("uvicorn.error")
        plain = cut_offs(server)
        uvicorn_log.addFilter(plain)
        threading.Thread(target=see_to_stop, args=(server, over), daemon=True).start()
        try:
            _Uvicorn(app, server, network).run(sockets=[sock])
        finally:
            over.set()
            uvicorn_log.removeFilter(plain)
