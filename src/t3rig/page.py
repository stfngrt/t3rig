"""The live, read-only board page. Runs the scheduler and shows its cards by column."""

import asyncio
import ipaddress
import socket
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

from t3rig.boards import card_ref
from t3rig.scheduler import Scheduler, now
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


def snapshot(scheduler: Scheduler) -> dict[str, Any]:
    """The board as plain data: every column's cards, each with the steps it has been through."""
    project = scheduler.project
    attempts: dict[str, list[dict]] = {}
    for record in scheduler.history.read():
        steps = attempts.setdefault(record["card"], [])
        if steps and steps[-1]["attempt"] != record["attempt"]:
            steps.clear()  # Only the card's latest attempt.
        steps.append(record)
    columns: dict[str, list[dict]] = {state: [] for state in project.tracker.states}
    for card in scheduler.cards.values():
        if card.state is None:
            continue
        run = scheduler.runs.get(card.id)
        records = attempts.get(card.id, [])
        if run and (not records or records[-1]["attempt"] != run.get("attempt")):
            records = []
        steps = [
            {"task": r["task"], "round": r["round"], "result": r["result"], "link": r["link"]}
            for r in records
        ]
        finished = bool(records) and run is None and records[-1]["result"] == "done"
        working, upcoming = False, []
        if run:
            working = "thread" in run and "target" not in run
            upcoming = run["steps"][run["step"] :]
        elif card.state == "ready":
            steps = []
            with suppress(TaskError):
                upcoming = list(project.select(card.labels)[1].steps)
        for index, task in enumerate(upcoming):
            current = working and index == 0
            steps.append(
                {
                    "task": task,
                    "round": run["round"] if run and index == 0 else 1,
                    "result": "current" if current else "next",
                    "link": run.get("link") if run and current else None,
                }
            )
        columns[card.state].append(
            {
                "id": card.id,
                "ref": card.ref,
                "title": card.title,
                "url": card.url,
                "steps": steps,
                "needs_input": card.id in scheduler.asking,
                "waiting_for": [card_ref(str(n)) for n in (run or {}).get("children", [])],
                "started": (run or {}).get("started"),
                "to_approve": card.state == "blocked" and finished,
                "reason": records[-1]["text"]
                if records and card.state == "blocked" and not finished
                else "",
                "unknown": run is None and card.state in {"running", "review"},
            }
        )
    return {
        "project": project.tracker.repo,
        "columns": [
            {"state": state, "name": name, "cards": columns[state]}
            for state, name in project.tracker.states.items()
        ],
    }


def summary(board: dict[str, Any]) -> list[str]:
    cards = {column["state"]: column["cards"] for column in board["columns"]}
    everyone = [card for column in cards.values() for card in column]
    needs = len(cards["blocked"]) + sum(card["needs_input"] for card in everyone)
    active = len(cards["running"]) + len(cards["review"])
    queued = len(cards["ready"])
    return [
        f"{needs} {'card needs' if needs == 1 else 'cards need'} you" if needs else "All clear",
        f"{active} in progress" if active else "Nothing in progress",
        f"{queued} ready" if queued else "Nothing ready",
    ]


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
        self.version = 0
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
        try:
            self.scheduler.tick()
            self.error = ""
            self.checked = now()
        except Exception as error:  # A dead loop would leave the page up with no work done.
            if self.error != str(error):
                self.log(f"Will retry: {error}")
            self.error = str(error)
        self.board = snapshot(self.scheduler)

    async def notify(self) -> None:
        async with self.changed:
            self.version += 1
            self.changed.notify_all()

    def close_streams(self) -> None:
        """End every open event stream, so the server can stop. Safe from a signal handler."""
        self.closing = True
        if self.loop is not None:
            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.notify()))

    async def run(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.step)
            except Exception as error:
                self.log(f"Will retry: {error!r}")
            await self.notify()
            await asyncio.sleep(self.interval)

    def fragment(self, name: str) -> str:
        return self.templates.get_template(f"_{name}.html").render(
            board=self.board,
            summary=summary(self.board),
            events=list(self.events),
            checked=self.checked,
            error=self.error,
            marks=MARKS,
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
