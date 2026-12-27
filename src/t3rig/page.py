"""The live, read-only board page. Runs the scheduler and shows its cards by column."""

import asyncio
import ipaddress
import socket
import threading
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, PackageLoader

from t3rig.scheduler import Scheduler, now
from t3rig.snapshot import snapshot, summary
from t3rig.threads import TaskError

HOST = "127.0.0.1"  # No login, so only reachable from another machine with `--host`.
ALLOWED_HOSTS = [HOST, "localhost"]
KEEPALIVE_SECONDS = 15
FRAGMENTS = ("summary", "board", "log")
MARKS = {"done": "✓", "changes": "↩", "blocked": "!", "waiting": "…", "withdrawn": "×"}


def ago(timestamp: str | None) -> str:
    if not timestamp:
        return "never"
    seconds = int((datetime.now(UTC) - datetime.fromisoformat(timestamp)).total_seconds())
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{seconds // size} {unit} ago"
    return "just now"


def sse_message(event: str, data: str) -> str:
    lines = "".join(f"data: {line}\n" for line in data.splitlines() or [""])
    return f"event: {event}\n{lines}\n"


class BoardServer:
    """The scheduler's loop and what the page shows of it."""

    def __init__(self, scheduler: Scheduler, interval: float):
        self.scheduler, self.interval = scheduler, interval
        self.events: deque[dict[str, str]] = deque(maxlen=200)
        self.print = scheduler.out
        scheduler.out = self.log
        self.checked: str | None = None
        self.error = ""
        self.board = snapshot(scheduler)
        self.lock = threading.RLock()  # Held while polling, and to change a card from the page.
        self.editable = True  # Whether the page may change the board.
        self.version = 0
        self.wake: asyncio.Event | None = None
        self.changed = asyncio.Condition()
        self.templates = Environment(loader=PackageLoader("t3rig", "templates"), autoescape=True)
        self.templates.filters["ago"] = ago
        self.closing = False
        self.loop: asyncio.AbstractEventLoop | None = None

    def log(self, text: str) -> None:
        """Print a line and add it to the page's log. Safe from any thread."""
        self.print(text)
        self.events.appendleft({"time": now(), "text": text})

    def step(self) -> None:
        """One poll, then a fresh copy of the board for the page. Blocking: run it in a thread."""
        with self.lock:
            try:
                self.scheduler.tick()
                self.error = ""
                self.checked = now()
            except Exception as error:  # A dead loop would leave the page up with no work done.
                if self.error != str(error):
                    self.log(f"Will retry: {error}")
                self.error = str(error)
            self.board = snapshot(self.scheduler)

    def refresh(self) -> None:
        """Show the scheduler's cards as they are now, and poll soon. Safe from any thread."""
        with self.lock:
            self.board = snapshot(self.scheduler)
        self.announce()
        if self.loop is not None and self.wake is not None:
            self.loop.call_soon_threadsafe(self.wake.set)

    def announce(self) -> None:
        """Have every open page fetch what changed. Safe from any thread."""
        if self.loop is not None:
            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.notify()))

    async def notify(self) -> None:
        async with self.changed:
            self.version += 1
            self.changed.notify_all()

    def close_streams(self) -> None:
        """End every open event stream, so the server can stop. Safe from a signal handler."""
        self.closing = True
        self.announce()

    async def run(self) -> None:
        self.wake = asyncio.Event()
        while True:
            self.wake.clear()
            try:
                await asyncio.to_thread(self.step)
            except Exception as error:
                self.log(f"Will retry: {error!r}")
            await self.notify()
            with suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), self.interval)

    def fragment(self, name: str) -> str:
        return self.templates.get_template(f"_{name}.html").render(
            board=self.board,
            summary=summary(self.board),
            events=list(self.events),
            checked=self.checked,
            error=self.error,
            marks=MARKS,
            editable=self.editable,
            choices=self.scheduler.project.selectors,
        )

    def paper(self, day: str | None) -> str | None:
        """The paper of this day, or the newest. Read from disk each time, so a new one shows."""
        from t3rig import paper  # It uses `snapshot`.

        days = paper.editions(self.scheduler.path)
        day = day or next(iter(days), None)
        edition = paper.read_edition(self.scheduler.path, day) if day else None
        if day and edition is None:
            return None
        name = self.board["project"].rpartition("/")[2]
        shown = paper.view(edition, day, days) if edition else {}
        return self.templates.get_template("paper.html").render(name=name, **shown)

    def page(self) -> str:
        fragments = {name: self.fragment(name) for name in FRAGMENTS}
        return self.templates.get_template("page.html").render(
            project=self.board["project"], **fragments
        )

    async def stream(self, disconnected: Callable[[], Awaitable[bool]]) -> AsyncIterator[str]:
        """Server-sent events: each fragment that changed, and a keepalive when nothing did."""
        seen = None
        sent: dict[str, str] = {}
        while not self.closing and not await disconnected():
            if seen != self.version:
                seen = self.version
                for name in FRAGMENTS:
                    html = self.fragment(name)
                    if sent.get(name) != html:
                        sent[name] = html
                        yield sse_message(name, html)
            idle = False
            async with self.changed:
                if seen == self.version:  # Checked under the lock, so no notify is missed.
                    try:
                        await asyncio.wait_for(self.changed.wait(), KEEPALIVE_SECONDS)
                    except TimeoutError:
                        idle = True
            if idle:  # Outside the lock, so a slow client can't hold up notify().
                yield ": keepalive\n\n"


def create_app(server: BoardServer, host: str = HOST) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        server.loop = asyncio.get_running_loop()
        task = asyncio.create_task(server.run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    # There's no login, so only this machine may change the board.
    server.editable = host in (*ALLOWED_HOSTS, "::1")
    app = FastAPI(title="t3rig", lifespan=lifespan)
    # Refuses DNS rebinding: another site's page resolving its name to 127.0.0.1. Ports are ignored.
    name = host.lower()
    # Starlette keeps the brackets of an IPv6 Host header, such as "[::1]:8765".
    allowed = [*ALLOWED_HOSTS, f"[{name}]" if ":" in name else name]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return server.page()

    @app.get("/paper", response_class=HTMLResponse)
    @app.get("/paper/{day}", response_class=HTMLResponse)
    def paper(day: str | None = None) -> str:
        html = server.paper(day)
        if html is None:
            raise HTTPException(404, "No paper for that day")
        return html

    @app.get("/fragments/{name}", response_class=HTMLResponse)
    def fragment(name: str) -> str:
        if name not in FRAGMENTS:
            raise HTTPException(404)
        return server.fragment(name)

    @app.get("/api/board")
    def board() -> dict[str, Any]:
        return server.board | {"checked": server.checked, "error": server.error}

    @app.get("/api/stream")
    def stream(request: Request) -> StreamingResponse:
        return StreamingResponse(
            server.stream(request.is_disconnected),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    return app


def listen(host: str, port: int) -> socket.socket:
    """Take the address before any work starts, so a busy port can't strand a claimed card."""
    try:
        wildcard = ipaddress.ip_address(host).is_unspecified
    except ValueError:
        wildcard = False  # A name, such as a machine's .local name.
    if wildcard or not host:
        # The Host check needs the one address the page is reached at.
        raise TaskError(f"--host {host!r}: give the one address to serve on, such as 192.168.5.10")
    try:
        family = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0][0]
        return socket.create_server((host, port), family=family)
    except OSError as error:
        raise TaskError(f"can't serve the page on {host}:{port}: {error}; try --port") from error


class _Uvicorn(uvicorn.Server):
    """Ends the event streams on Ctrl-C; otherwise an open page keeps the server waiting."""

    def __init__(self, config: uvicorn.Config, on_exit: Callable[[], None]) -> None:
        super().__init__(config)
        self.on_exit = on_exit

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self.on_exit()
        super().handle_exit(sig, frame)


def serve(scheduler: Scheduler, interval: float, host: str, port: int) -> None:
    """Run the scheduler and its page in the foreground until Ctrl-C."""
    with listen(host, port) as sock:
        server = BoardServer(scheduler, interval)
        shown = f"[{host}]" if ":" in host else host
        print(f"Board: http://{shown}:{port}/", flush=True)
        if host != HOST:
            print("Anyone who can reach this address can read the page; it has no login.")
        config = uvicorn.Config(create_app(server, host), log_level="warning")
        _Uvicorn(config, server.close_streams).run(sockets=[sock])
