"""The live pages: the daily paper, the board, and what needs you. Runs the scheduler."""

import asyncio
import ipaddress
import socket
import threading
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, date, datetime, time
from pathlib import Path
from types import FrameType
from typing import Annotated, Any

import uvicorn
from fastapi import APIRouter, Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, PackageLoader

from t3rig import merges, paper, settings
from t3rig.boards import card_ref
from t3rig.markdown import markdown
from t3rig.mcp import LOGIN, read_sign_in, renew
from t3rig.moves import moves
from t3rig.pause import pause, read_pause, resume, when
from t3rig.scheduler import QUESTIONS, Scheduler, now, unmarked
from t3rig.snapshot import (
    about_sign_in,
    held,
    in_order,
    needing,
    snapshot,
    summary,
    urgent,
)
from t3rig.state import load_state, save_state
from t3rig.t3 import T3Error
from t3rig.threads import T3, T3Code, TaskError

HOST = "127.0.0.1"  # No login, so only reachable from another machine with `--host`.
ALLOWED_HOSTS = [HOST, "localhost"]
KEEPALIVE_SECONDS = 15
FRAGMENTS = ("pause", "summary", "board", "log", "badge", "renew", "needs", "merges", "writing")
MARKS = {"done": "✓", "changes": "↩", "blocked": "!", "waiting": "…", "withdrawn": "×"}


def lasted(timestamp: str) -> str:
    """How long ago this was, or "" for less than a minute."""
    seconds = int((datetime.now(UTC) - datetime.fromisoformat(timestamp)).total_seconds())
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{seconds // size} {unit}"
    return ""


def ago(timestamp: str | None) -> str:
    if not timestamp:
        return "never"
    long = lasted(timestamp)
    return f"{long} ago" if long else "just now"


def clock(timestamp: str) -> str:
    """The time of day, on this machine's clock."""
    return f"{datetime.fromisoformat(timestamp).astimezone():%H:%M:%S}"


def waited(timestamp: str) -> str:
    return f"It has waited {lasted(timestamp) or 'less than a minute'}"


def sse_message(event: str, data: str) -> str:
    lines = "".join(f"data: {line}\n" for line in data.splitlines() or [""])
    return f"event: {event}\n{lines}\n"


class BoardServer:
    """The scheduler's loop and what the page shows of it."""

    def __init__(self, scheduler: Scheduler, interval: float, t3: T3 | None = None):
        self.scheduler, self.interval = scheduler, interval
        self.events: deque[dict[str, str]] = deque(maxlen=200)
        self.print = scheduler.out
        scheduler.out = self.log
        self.checked: str | None = None
        self.error = ""
        self.board = snapshot(scheduler)
        scheduler.show = self.show
        self.merging = scheduler.configured.merge_requests
        self.listing: merges.Listing | None = None  # The merge requests, as last seen.
        self.listing_error = ""
        self.lock = threading.RLock()  # Held while polling, and to change a card from the page.
        self.editable = True  # Whether the page may change the board.
        self.t3 = t3 or scheduler.t3  # For the paper, whose writing runs beside the polls.
        self.options = scheduler.path.with_suffix(".paper.json")
        self.every: str = load_state(self.options).get("at", "")  # When the paper is due, "07:00".
        self.tried: date | None = None  # The last day the paper was started because it was due.
        self.writing = False
        self.written = ""
        self.paper_error = ""
        self.version = 0
        self.wake: asyncio.Event | None = None
        self.changed = asyncio.Condition()
        self.templates = Environment(loader=PackageLoader("t3rig", "templates"), autoescape=True)
        self.templates.filters["ago"] = ago
        self.templates.filters["clock"] = clock
        self.templates.filters["when"] = when
        self.templates.filters["waited"] = waited
        self.templates.filters["markdown"] = markdown
        self.templates.filters["unmarked"] = unmarked
        self.templates.globals["login"] = LOGIN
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
        moment = datetime.now().astimezone()
        if self.is_due(moment) and not self.scheduler.paused():
            self.tried = moment.date()
            self.start_paper()

    def look_up(self) -> None:
        """Ask the code host for the merge requests. Blocking: run it in a thread. It runs beside
        the polls, so a host that fails or hangs holds up nothing else, and what it said last
        stays."""
        try:
            self.listing, error = merges.look_up(self.scheduler), ""
        except Exception as caught:
            error = str(caught)
        if error and error != self.listing_error:
            self.log(f"Couldn't list the merge requests, will retry: {error}")
        self.listing_error = error

    def show(self) -> None:
        """Show the scheduler's cards as they are now. Safe from any thread."""
        with self.lock, suppress(TaskError):  # The next poll says what's wrong.
            self.board = snapshot(self.scheduler)
        self.announce()

    def refresh(self) -> None:
        """`show`, and poll soon. Safe from any thread."""
        self.show()
        self.poll_soon()

    def pause(self) -> None:
        """Start nothing new. Takes no lock, so it works at once, also during a poll."""
        pause(self.scheduler.path, "from the board page")
        self.announce()

    def resume(self) -> None:
        """Go on, with a poll as soon as none is running. Takes no lock either."""
        resume(self.scheduler.path)
        self.poll_soon()

    def renew(self, key: str) -> str:
        """Renew the T3 sign-in that a page showed, and poll with the new one. Doesn't wait for a
        poll that's running."""
        try:
            found = renew(key)
        except T3Error as error:
            self.log(f"Couldn't renew the T3 sign-in: {error}")
            self.announce()
            raise
        self.poll_soon()
        return f"The T3 sign-in now lasts until {when(found.ends)}."

    def poll_soon(self) -> None:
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

    def stop(self) -> None:
        """t3rig was told to stop: end the streams, and don't let a poll hold it up by going live.
        Safe from a signal handler."""
        self.scheduler.stopping.set()
        self.close_streams()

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

    async def watch(self) -> None:
        """Look the merge requests up as often as the board is polled."""
        while True:
            await asyncio.to_thread(self.look_up)
            await self.notify()
            await asyncio.sleep(self.interval)

    def schedule(self, at: str) -> None:
        """Write the paper every day at this time, such as "07:00", or never for ""."""
        if at:
            time.fromisoformat(at)
        save_state(self.options, {"at": at})
        self.every = at

    def is_due(self, moment: datetime) -> bool:
        if not self.every or self.writing or self.tried == moment.date():
            return False
        due = datetime.combine(moment.date(), time.fromisoformat(self.every)).astimezone()
        edition = paper.read_edition(self.scheduler.path, moment.date().isoformat())
        return moment >= due and not (edition and datetime.fromisoformat(edition["to"]) >= due)

    def start_paper(self) -> bool:
        """Write today's paper in the background. False if that's already happening."""
        with self.lock:
            if self.writing:
                return False
            self.writing, self.paper_error = True, ""
        threading.Thread(target=self.write_paper, daemon=True).start()
        self.announce()
        return True

    def write_paper(self) -> None:
        scheduler = self.scheduler
        try:
            with self.lock:  # Not while a poll is moving cards.
                desk = Scheduler(scheduler.configured, scheduler.board, self.t3, scheduler.path)
                facts = paper.gather(desk, datetime.now().astimezone(), self.listing)
            paper.publish(scheduler.project, self.t3, scheduler.path, facts)
            self.written = now()
            self.log("Today's paper is written")
        except Exception as error:  # Shown on the page, where it was asked for.
            self.paper_error = str(error)
            self.log(f"Today's paper wasn't written: {error}")
        self.writing = False
        self.announce()

    def shown(self) -> tuple[dict[str, Any], dict[str, str] | None]:
        """The board as the pages show it, and the pause as it is right now."""
        paused = read_pause(self.scheduler.path)
        board = held(self.board) if paused else self.board
        if self.merging:
            board = merges.view(self.scheduler, board, self.listing, bool(paused))
        return board, paused

    def has_board(self) -> bool:
        """Whether t3rig has read the board since it started. Until then it looks empty."""
        return bool(self.checked) or any(column["cards"] for column in self.board["columns"])

    def on_board(self, card_id: str | None) -> bool:
        return any(card["id"] == card_id for c in self.board["columns"] for card in c["cards"])

    def about(self, board: dict[str, Any], card_id: str) -> dict[str, Any]:
        """What only a card's own page shows. Its card is None once it has left the board."""
        found = [(card, c["name"]) for c in board["columns"] for card in c["cards"]]
        card, column = next(((x, name) for x, name in found if x["id"] == card_id), (None, ""))
        source = self.scheduler.cards.get(card_id)
        listed = board.get("merge_requests") or {"open": [], "merged": []}
        rows = [r for r in listed["open"] + listed["merged"] if r["ref"] == card_ref(card_id)]
        return {
            "card": card,
            "ref": card_ref(card_id),
            "column": column,
            "body": source.body if source else "",
            "request": next(iter(rows), None),
            "default": self.scheduler.project.default,
        }

    def fragment(self, name: str, card_id: str | None = None) -> str:
        """`card_id` is for the fragment "card" alone, the part of its page that updates."""
        today = date.today().isoformat()
        board, paused = self.shown()
        sign_in = read_sign_in()
        about = about_sign_in(sign_in)
        working = [
            {"ref": card_ref(i), "link": self.scheduler.runs.get(i, {}).get("link")}
            for i in self.scheduler.working()
        ]
        return self.templates.get_template(f"_{name}.html").render(
            board=board,
            paused=paused,
            working=working,
            summary=summary(board, about),
            sign_in=sign_in,
            about_sign_in=about,
            needing=needing(board),
            groups=in_order(board),
            urgent=urgent(board),
            listing_error=self.listing_error,
            events=list(self.events),
            checked=self.checked,
            error=self.error,
            marks=MARKS,
            editable=self.editable,
            choices=self.scheduler.project.selectors,
            writing=self.writing,
            written=self.written,
            paper_error=self.paper_error,
            has_today=today in paper.editions(self.scheduler.path)[:1],
            **(self.about(board, card_id) if card_id else {}),
        )

    def page(self, here: str, template: str | None = None, **values: Any) -> str:
        fragments = {name: self.fragment(name) for name in FRAGMENTS}
        project = self.board["project"]
        return self.templates.get_template(f"{template or here}.html").render(
            fragments
            | {"here": here, "project": project, "name": project.rpartition("/")[2]}
            | {"merging": self.merging}
            | {"editable": self.editable, "marks": MARKS, "every": self.every}
            | values
        )

    def paper(self, day: str | None = None, place: int = 0) -> str | None:
        """A paper's front page, or one of its stories. None if there's no such paper or story."""
        path, today = self.scheduler.path, date.today()
        days = paper.editions(path)
        day = day or next(iter(days), None)
        values: dict[str, Any] = {}
        if day:
            edition = paper.read_edition(path, day)
            if edition is None or not 0 <= place <= len(paper.stories(edition)):
                return None
            values = paper.view(edition, day, days, today)
            values["story"] = values["stories"][place - 1] if place else None
        # A card on the board has its own page here. A closed one is only in the tracker.
        cards = [card for column in self.board["columns"] for card in column["cards"]]
        pages = {card["url"]: f"/cards/{card['id']}" for card in cards}
        return self.page(
            "paper",
            **{"when": "No paper yet", "place": place} | values,
            tree=paper.tree(path, day, today),
            today=today.isoformat(),
            pages=pages,
        )

    def card(self, card_id: str) -> str:
        """A card's page. It loads the comments by itself, so a slow tracker doesn't hold it up."""
        if not self.on_board(card_id):
            return self.page("card", "nocard", ref=card_ref(card_id), checked=self.checked)
        return self.page("card", card=self.fragment("card", card_id), card_id=card_id)

    def comments(self, card_id: str) -> str | None:
        """A card's comments, asked for now. None if it isn't on the board."""
        card = self.scheduler.cards.get(card_id)
        if card is None:
            return None
        board, said, error = self.scheduler.board, [], ""
        try:
            for i, text in board.comments(card_id):
                said.append({"url": board.comment_url(card, i), "text": text})
        except Exception as caught:  # Also an odd answer. The rest of the page is still right.
            said, error = [], str(caught) or repr(caught)
        asked = [i for i, comment in enumerate(said) if QUESTIONS in comment["text"]]
        return self.templates.get_template("_comments.html").render(
            comments=said, error=error, last_round=asked[-1] if asked else None, url=card.url
        )

    def settings(self) -> str:
        view = settings.view(self.scheduler.configured, self.scheduler.path)
        return self.page("settings", **view, sign_in=read_sign_in())

    def archive(self, q: str) -> str:
        path = self.scheduler.path
        found = paper.search(path, q) if q else paper.editions(path)
        months: dict[str, list] = {}
        for entry in paper.headlines(path, found):
            month = f"{date.fromisoformat(entry['day']):%B %Y}"
            months.setdefault(month, []).append(entry)
        today = date.today()
        tree = paper.tree(path, None, today)
        values = {"q": q, "tree": tree, "today": today.isoformat()}
        return self.page("archive", **values, months=list(months.items()))

    async def stream(
        self, disconnected: Callable[[], Awaitable[bool]], card_id: str | None = None
    ) -> AsyncIterator[str]:
        """Server-sent events: each fragment that changed, and a keepalive when nothing did. With
        `card_id`, that card's page gets its own one too."""
        names = [*FRAGMENTS, *(["card"] if card_id else [])]
        seen = None
        sent: dict[str, str] = {}
        while not self.closing and not await disconnected():
            if seen != self.version:
                seen = self.version
                for name in names:
                    if name in ("card", "needs") and not self.has_board():
                        continue  # An open page keeps its cards, and what's written to them.
                    html = self.fragment(name, card_id if name == "card" else None)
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


def may_change(server: BoardServer) -> Callable[..., None]:
    """Guards what changes something. There's no login, so it takes this machine, and a header that
    another website's page can't send without asking first."""

    def check(x_t3rig: Annotated[str | None, Header()] = None) -> None:
        if not server.editable or x_t3rig != "1":
            raise HTTPException(403, "Only the page on this machine can change things")

    return check


def create_app(server: BoardServer, host: str = HOST) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        server.loop = asyncio.get_running_loop()
        loops = [server.run(), *([server.watch()] if server.merging else [])]
        tasks = [asyncio.create_task(loop) for loop in loops]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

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
    @app.get("/paper/{day}", response_class=HTMLResponse)
    @app.get("/paper/{day}/{place}", response_class=HTMLResponse)
    def front_page(day: str | None = None, place: int = 0) -> str:
        html = server.paper(day, place)
        if html is None:
            raise HTTPException(404, "There's no such paper")
        return html

    @app.get("/board", response_class=HTMLResponse)
    def board_page() -> str:
        return server.page("board")

    @app.get("/cards/{card_id}", response_class=HTMLResponse)
    def card_page(card_id: str) -> HTMLResponse:
        return HTMLResponse(server.card(card_id), 200 if server.on_board(card_id) else 404)

    @app.get("/cards/{card_id}/comments", response_class=HTMLResponse)
    def card_comments(card_id: str) -> str:
        html = server.comments(card_id)
        if html is None:
            raise HTTPException(404, "This card isn't on the board")
        return html

    @app.get("/needs", response_class=HTMLResponse)
    def needs_page() -> str:
        return server.page("needs")

    if server.merging:

        @app.get("/merge-requests", response_class=HTMLResponse)
        def merge_requests_page() -> str:
            return server.page("merges")

    @app.get("/archive", response_class=HTMLResponse)
    def archive(q: str = "") -> str:
        return server.archive(q.strip())

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page() -> str:
        return server.settings()

    options = APIRouter(dependencies=[Depends(may_change(server))])

    @options.post("/api/paper", status_code=202)
    def write_paper() -> dict[str, bool]:
        return {"started": server.start_paper()}

    @options.post("/api/paper/schedule")
    def schedule(at: Annotated[str, Body(embed=True)]) -> dict[str, str]:
        try:
            server.schedule(at)
        except ValueError as error:
            raise HTTPException(400, "Give a time such as 07:00") from error
        return {"at": server.every}

    @options.post("/api/pause")
    def pause_t3rig() -> dict[str, Any]:
        server.pause()
        return {"paused": server.shown()[1]}

    @options.post("/api/resume")
    def resume_t3rig() -> dict[str, Any]:
        server.resume()
        return {"paused": server.shown()[1]}

    @options.post("/api/sign-in/renew", response_class=PlainTextResponse)
    def renew_sign_in(key: Annotated[str, Body(embed=True)]) -> str:
        """The key is the sign-in that the page showed. A level that a request names is ignored."""
        try:
            return server.renew(key)
        except T3Error as error:
            raise HTTPException(502, str(error)) from error

    def set_up(action: Callable[..., None], what: Any) -> dict[str, Any]:
        """Change the settings. Takes no lock that a poll holds, so it works at once."""
        scheduler = server.scheduler
        try:
            action(scheduler.configured, scheduler.path, what)
        except TaskError as error:
            raise HTTPException(400, str(error)) from error
        server.poll_soon()
        return {"changed": settings.read_changes(scheduler.path)}

    @options.post("/api/settings")
    def change_settings(changes: Annotated[dict[str, Any], Body(embed=True)]) -> dict[str, Any]:
        return set_up(settings.change, changes)

    @options.post("/api/settings/back")
    def go_back(setting: Annotated[str, Body(embed=True)]) -> dict[str, Any]:
        return set_up(settings.go_back, setting)

    app.include_router(options)
    app.include_router(moves(server, may_change(server)))

    @app.get("/fragments/{name}", response_class=HTMLResponse)
    def fragment(name: str) -> str:
        if name not in FRAGMENTS:
            raise HTTPException(404)
        return server.fragment(name)

    @app.get("/api/board")
    def board() -> dict[str, Any]:
        board, paused = server.shown()
        if server.merging:
            board["merge_requests"]["error"] = server.listing_error
        return board | {"checked": server.checked, "error": server.error, "paused": paused}

    @app.get("/api/stream")
    def stream(request: Request, card: str | None = None) -> StreamingResponse:
        return StreamingResponse(
            server.stream(request.is_disconnected, card),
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
    """Calls `on_exit` on Ctrl-C or SIGTERM, before the server waits for open pages and the poll."""

    def __init__(self, config: uvicorn.Config, on_exit: Callable[[], None]) -> None:
        super().__init__(config)
        self.on_exit = on_exit

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        self.on_exit()
        super().handle_exit(sig, frame)


def serve(scheduler: Scheduler, interval: float, host: str, port: int) -> None:
    """Run the scheduler and its page in the foreground until Ctrl-C."""
    with listen(host, port) as sock:
        server = BoardServer(scheduler, interval, T3Code())
        shown = f"[{host}]" if ":" in host else host
        print(f"Pages: http://{shown}:{port}/", flush=True)
        if host != HOST:
            print("Anyone who can reach this address can read the pages; they have no login.")
        config = uvicorn.Config(create_app(server, host), log_level="warning")
        _Uvicorn(config, server.stop).run(sockets=[sock])
