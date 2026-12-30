"""The live pages: the daily paper, the board, and what needs you. Runs the scheduler."""

import asyncio
import ipaddress
import logging
import os
import socket
import threading
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import (
    AbstractContextManager,
    asynccontextmanager,
    contextmanager,
    nullcontext,
    suppress,
)
from contextvars import ContextVar
from datetime import UTC, date, datetime, time
from functools import partial
from hashlib import sha256
from mimetypes import guess_type
from pathlib import Path
from time import monotonic, sleep
from types import FrameType
from typing import Annotated, Any
from urllib.parse import urlencode

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response, StreamingResponse
from jinja2 import Environment, PackageLoader
from starlette.types import Receive, Scope, Send

from t3rig import done, finished, merges, paper, questions
from t3rig.boards import card_ref
from t3rig.devices import Devices
from t3rig.guard import HOST, LOCAL, Guard, cookie_name
from t3rig.markdown import in_line, markdown
from t3rig.mcp import LOGIN, read_sign_in, renew
from t3rig.moves import moves
from t3rig.pause import pause, read_pause, resume, when
from t3rig.prompts import QUESTIONS, unmarked
from t3rig.scheduler import LOOK_SECONDS, Scheduler, now
from t3rig.services import CODE_HOSTS, uploads
from t3rig.settings import shown as brief
from t3rig.settings_pages import pages
from t3rig.snapshot import (
    about_sign_in,
    held,
    in_order,
    many,
    needing,
    rounds,
    snapshot,
    summary,
    urgent,
    with_lead,
)
from t3rig.state import load_state, save_state
from t3rig.t3 import T3Error
from t3rig.threads import T3, T3Code, TaskError

KEEPALIVE_SECONDS = 15
RETRY_SECONDS = 10  # Until the network address is tried again.
# What a stop waits for, one after the other: work that's under way, open requests at the network
# address, and those at the local one. Together that's less than the 90 seconds after which systemd
# kills t3rig.
CHANGE_SECONDS = 60  # For a change to a card. As long as one call of a tracker's program may take.
POLL_SECONDS = 5  # For a poll, at the same time. What it doesn't finish, the next start takes up.
CUT_SECONDS = 5  # For the requests at each address, such as from a phone that's gone.
SLOW_SECONDS = 10  # After this long, the log says what a stop waits for.
LAST_SECONDS = 80  # Then t3rig ends whatever still runs.
# The address of the server that's shutting down, for what uvicorn logs meanwhile.
CLOSING: ContextVar[tuple[str, int] | None] = ContextVar("closing", default=None)
STREAM_SECONDS = 24 * 60 * 60  # Then a paired device connects again, which renews its cookie.
FRAGMENTS = (
    *("pause", "summary", "board", "log", "badge", "renew", "needs", "merges", "writing"),
    *("filling_cards", "filling_requests", "asks"),
)
# The last row that's shown, as `done.py` names it.
AfterCard = Annotated[str, Query(pattern=r"^(\S+ \S+)?$")]
AfterRequest = Annotated[str, Query(pattern=r"^(\S* \S* \S+)?$")]
Shown = Annotated[int, Query(ge=1)]  # How many rows a list's part has.
MARKS = {"done": "✓", "changes": "↩", "blocked": "!", "waiting": "…", "withdrawn": "×"}
MARKS |= {"skipped": "»"}  # A check that wasn't needed again.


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


def on(timestamp: str) -> str:
    """A day and time, on this machine's clock."""
    moment = datetime.fromisoformat(timestamp).astimezone()
    return f"{moment.day} {moment:%B %Y, %H:%M}"


def address(path: str, **asked: Any) -> str:
    """A list's own address, with only what differs from the plain list."""
    if asked["shown"] <= done.PART:
        del asked["shown"]
    query = urlencode({key: value for key, value in asked.items() if value})
    return f"{path}?{query}" if query else path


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
        self.merging = scheduler.project.merge_requests
        self.listing: merges.Listing | None = None  # The merge requests, as last seen.
        self.listing_error = ""
        self.fill_error = ""
        self.lock = threading.RLock()  # Held while polling, and to change a card from the page.
        self.devices = Devices(scheduler.path)
        self.network: str | None = None  # The address for paired devices, if there is one.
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
        # While going live, the main folder already has the next version's files. This one keeps the
        # templates it started with: all are read below, and never again.
        loader = PackageLoader("t3rig", "templates")
        self.templates = Environment(loader=loader, autoescape=True, auto_reload=False)
        self.templates.filters["ago"] = ago
        self.templates.filters["clock"] = clock
        self.templates.filters["when"] = when
        self.templates.filters["on"] = on
        self.templates.filters["waited"] = waited
        self.templates.filters["markdown"] = partial(
            markdown, uploads=uploads(scheduler.project.tracker, scheduler.project.code_host)
        )
        self.templates.filters["in_line"] = in_line
        self.templates.filters["unmarked"] = unmarked
        self.templates.filters["many"] = many
        self.templates.filters["brief"] = brief
        self.templates.globals["login"] = LOGIN
        self.templates.globals["address"] = address
        code = scheduler.project.code_host
        self.templates.globals["host"] = CODE_HOSTS[code.kind].name if code else ""
        self.tag_problems: dict[str, str] = {}  # Why a tag couldn't be created, by its name.
        for name in self.templates.list_templates():
            self.templates.get_template(name)
        self.closing = False
        # What's under way, with how long a stop waits for it, and a request's address here.
        self.work: dict[object, tuple[str, float, tuple[str, int] | None]] = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    def log(self, text: str) -> None:
        """Print a line and add it to the page's log. Safe from any thread."""
        self.print(text)
        self.events.appendleft({"time": now(), "text": text})

    @contextmanager
    def at_work(
        self, what: str, seconds: float = 0, at: tuple[str, int] | None = None
    ) -> Iterator[None]:
        """Something is under way that a stop waits for, for this long. Safe from any thread."""
        key = object()
        self.work[key] = what, seconds, at
        try:
            yield
        finally:
            del self.work[key]

    def changing(self, what: str) -> AbstractContextManager[None]:
        """`at_work` for what shouldn't be left halfway."""
        return self.at_work(what, CHANGE_SECONDS)

    def waiting(self, at: tuple[str, int] | None = None) -> str:
        """What's under way, or only the open requests at this address."""
        found = list(self.work.values())
        return ", ".join(what for what, _, where in found if at is None or where == at)

    def step(self) -> None:
        """One poll, then a fresh copy of the board for the page. Blocking: run it in a thread."""
        with self.lock, self.at_work("a poll", POLL_SECONDS):
            if self.closing:  # The lock can come late, and a stop may not wait for this one.
                return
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
            with self.at_work("the list of merge requests"):
                self.listing, error = merges.look_up(self.scheduler), ""
        except Exception as caught:
            error = str(caught)
        if error and error != self.listing_error:
            self.log(f"Couldn't list the merge requests, will retry: {error}")
        self.listing_error = error
        if not error:
            self.beside(lambda: finished.keep_requests(self.scheduler, self.listing.requests))

    def beside(self, action: Callable[[], Any]) -> Any:
        """Do something for the finished cards and merge requests. If it fails, nothing else does,
        and the reason is said once."""
        try:
            found, error = action(), ""
        except Exception as caught:
            found, error = None, str(caught) or repr(caught)
        if error and error != self.fill_error:
            self.log(f"Couldn't keep all of what has finished, will retry: {error}")
        self.fill_error = error
        return found

    def fill(self) -> bool:
        """Get what the copies of finished cards are missing. Blocking: run it in a thread. Also
        while the polls fail: that can be for a reason that has nothing to do with these."""
        with self.at_work("the copies of finished cards"):
            return bool(self.beside(lambda: finished.fill(self.scheduler)))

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
            with self.changing("renewing the T3 sign-in"):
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

    def stop(self) -> None:
        """t3rig was told to stop: end the event streams, start nothing new, and don't let a poll
        hold it up by going live. Safe from a signal handler, also from a second one that
        interrupts the first: setting the event takes a lock, so only the first may do it."""
        if self.closing:
            return
        self.closing = True
        self.scheduler.stopping.set()
        self.announce()

    async def run(self) -> None:
        self.wake = asyncio.Event()
        while not self.closing:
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

    async def watch_answers(self) -> None:
        """Poll as soon as someone answered, passed on or objected, here or with a command."""
        path = self.scheduler.path
        seen = await asyncio.to_thread(questions.mark, path)
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            with suppress(TaskError):  # The next poll says what's wrong with the database.
                newest = await asyncio.to_thread(questions.mark, path)
                if newest != seen:
                    seen = newest
                    self.poll_soon()

    async def keep_filling(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            if await asyncio.to_thread(self.fill):
                await self.notify()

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
                desk = Scheduler(scheduler.project, scheduler.board, self.t3, scheduler.path)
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
        board = rounds(self.scheduler, held(self.board) if paused else self.board)
        if self.merging:
            kept = done.kept(self.scheduler.path)
            board = merges.view(self.scheduler, board, self.listing, bool(paused), kept)
        return with_lead(self.scheduler, board), paused

    def has_board(self) -> bool:
        """Whether t3rig has read the board since it started. Until then it looks empty."""
        return bool(self.checked) or any(column["cards"] for column in self.board["columns"])

    def columns(self) -> dict[str, str]:
        """The state of the column each card on the board is in, by its id."""
        return {card["id"]: c["state"] for c in self.board["columns"] for card in c["cards"]}

    def copy(self, card_id: str) -> dict[str, Any] | None:
        """A finished card to read, unless it's open again. One that's still open in Done has
        nothing to answer, so its page is the same."""
        open_ = self.columns().get(card_id, "done") != "done" or card_id in self.scheduler.runs
        return None if open_ else done.card(self.scheduler, card_id)

    def for_you(self) -> list[dict[str, Any]]:
        """What the lead answered in the last 7 days, the newest first."""
        since = questions.week(self.scheduler.clock())
        return [questions.view(row) for row in questions.by_lead(self.scheduler.path, since)]

    def rounds(self, card_id: str, but: list[Any] | None = None) -> list[list[dict[str, Any]]]:
        """A card's question rounds, the newest first, without the one its agent waits at (`but`)
        and the lead's that are still open."""
        found = questions.of_card(self.scheduler.path, card_id)
        found = [x for x in found if [x[0]["attempt"], x[0]["turn"]] != but]
        found = [x for x in found if not (x[0]["from_lead"] and any(q["open"] for q in x))]
        return [[questions.view(row) for row in rows] for rows in reversed(found)]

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
            "earlier": self.rounds(card_id, card and card["asked"]),
            "finished": self.copy(card_id) is not None,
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
            every_card=[card for column in board["columns"] for card in column["cards"]],
            urgent=urgent(board),
            listing_error=self.listing_error,
            events=list(self.events),
            checked=self.checked,
            error=self.error,
            marks=MARKS,
            choices=self.scheduler.project.selectors,
            writing=self.writing,
            written=self.written,
            paper_error=self.paper_error,
            for_you=self.for_you() if name == "needs" else [],
            filling=done.filling(self.scheduler, self.columns())
            if name.startswith("filling")
            else None,
            fill_error=self.fill_error,
            has_today=today in paper.editions(self.scheduler.path)[:1],
            **(self.about(board, card_id) if card_id else {}),
        )

    def page(self, here: str, template: str | None = None, **values: Any) -> str:
        """`values` can have functions, for what has to be as new as the fragments at least. Then
        an open page loads it again if it changes meanwhile."""
        fragments = {name: self.fragment(name) for name in FRAGMENTS}
        values = {key: value() if callable(value) else value for key, value in values.items()}
        project = self.board["project"]
        return self.templates.get_template(f"{template or here}.html").render(
            fragments
            | {"here": here, "project": project, "name": project.rpartition("/")[2]}
            | {"merging": self.merging}
            | {"marks": MARKS, "every": self.every}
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
        # What has no page here is only in the tracker.
        pages = {url: f"/cards/{card}" for card, url in done.kept(path).items() if url}
        cards = [card for column in self.board["columns"] for card in column["cards"]]
        pages |= {card["url"]: f"/cards/{card['id']}" for card in cards}
        return self.page(
            "paper",
            **{"when": "No paper yet", "place": place} | values,
            tree=paper.tree(path, day, today),
            today=today.isoformat(),
            pages=pages,
        )

    def card(self, card_id: str) -> str | None:
        """A card's page. It loads the comments by itself, so a slow tracker doesn't hold it up. A
        finished one's page has them already. None if t3rig knows no such card."""
        if copy := self.copy(card_id):
            return self.page("card", "finished", copy=copy, earlier=self.rounds(card_id))
        if card_id not in self.columns():
            return None
        return self.page("card", card=self.fragment("card", card_id), card_id=card_id)

    def no_card(self, card_id: str) -> str:
        return self.page("card", "nocard", ref=card_ref(card_id), checked=self.checked)

    def done(self, **asked: Any) -> dict[str, Any]:
        return done.cards(self.scheduler, self.columns(), **asked)

    def ended_requests(self, **asked: Any) -> dict[str, Any]:
        pages = done.kept(self.scheduler.path).keys() | self.columns().keys()
        return done.requests(self.scheduler, pages, **asked)

    def rows(self, name: str, found: dict[str, Any]) -> str:
        """The part of a list that a page asks for by itself, with the new number of hits."""
        return self.templates.get_template(f"_{name}.html").render(found=found, alone=True)

    def comments(self, card_id: str) -> str | None:
        """A card's comments, asked for now. None if it isn't on the board."""
        card = self.scheduler.cards.get(card_id)
        if card is None:
            return None
        board, said, error = self.scheduler.board, [], ""
        try:
            with self.at_work(f"the comments of {card.ref}"):
                for i, text in board.comments(card_id):
                    said.append({"url": board.comment_url(card, i), "text": text})
        except Exception as caught:  # Also an odd answer. The rest of the page is still right.
            said, error = [], str(caught) or repr(caught)
        asked = [i for i, comment in enumerate(said) if QUESTIONS in comment["text"]]
        return self.templates.get_template("_comments.html").render(
            comments=said, error=error, last_round=asked[-1] if asked else None, url=card.url
        )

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
        self, ended: Callable[[], Awaitable[bool]], card_id: str | None = None
    ) -> AsyncIterator[str]:
        """Server-sent events: each fragment that changed, and a keepalive when nothing did. With
        `card_id`, that card's page gets its own one too."""
        names = [*FRAGMENTS, *(["card"] if card_id else [])]
        seen = None
        sent: dict[str, str] = {}
        while not self.closing and not await ended():
            if seen != self.version:
                seen = self.version
                for name in names:
                    if await ended():
                        return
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


class KeptFiles:
    """The files that the pages load, as they were when t3rig started, like the templates."""

    def __init__(self, folder: Path):
        self.files = {path.name: path.read_bytes() for path in folder.iterdir()}
        self.tags = {
            name: f'"{sha256(file).hexdigest()[:32]}"' for name, file in self.files.items()
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        name = request.url.path.removeprefix("/static/")
        response = PlainTextResponse("Not Found", 404)
        if request.method not in ("GET", "HEAD"):
            response = PlainTextResponse("Method Not Allowed", 405)
        elif name in self.files:
            headers = {"ETag": self.tags[name], "Cache-Control": "no-cache"}
            if self.tags[name] in request.headers.get("if-none-match", ""):
                response = Response(status_code=304, headers=headers)
            else:
                kind = guess_type(name)[0] or "text/plain"
                response = Response(self.files[name], media_type=kind, headers=headers)
        await response(scope, receive, send)


def create_app(server: BoardServer, host: str | None = None) -> FastAPI:
    """`host` is the network address, where only paired devices see and change anything."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        server.loop = asyncio.get_running_loop()
        loops = [
            server.run(),
            server.keep_filling(),
            server.watch_answers(),
            *([server.watch()] if server.merging else []),
        ]
        tasks = [asyncio.create_task(loop) for loop in loops]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(title="t3rig", lifespan=lifespan)
    app.add_middleware(
        Guard,
        devices=server.devices,
        cookie=cookie_name(server.scheduler.path),
        code_page=server.templates.get_template("pair.html").render(),
        host=host,
        opened=server.at_work,
    )
    app.mount("/static", KeptFiles(Path(__file__).parent / "static"), name="static")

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
        html = server.card(card_id)
        return HTMLResponse(html or server.no_card(card_id), 200 if html else 404)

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
        def merge_requests_page(card: str = "", shown: Shown = done.PART) -> str:
            return server.page(
                "merges", found=lambda: server.ended_requests(card=card, shown=shown)
            )

        @app.get("/merge-requests/list", response_class=HTMLResponse)
        def merge_requests_list(
            card: str = "", after: AfterRequest = "", shown: Shown = done.PART
        ) -> HTMLResponse:
            found = server.ended_requests(card=card, after=after, shown=shown)
            return listed("ended", found, "/merge-requests", card=card)

    def listed(name: str, found: dict[str, Any], path: str, **asked: str) -> HTMLResponse:
        """A part of a list. The page's address then is that of the list as it's shown."""
        now_at = address(path, **asked, shown=max(found["end"], done.PART))
        # Never kept by the browser: "Back" would show a part in place of the page.
        headers = {"HX-Replace-Url": now_at, "Cache-Control": "no-store"}
        return HTMLResponse(server.rows(name, found), headers=headers)

    @app.get("/done", response_class=HTMLResponse)
    def done_page(q: str = "", workflow: str = "", how: str = "", shown: Shown = done.PART) -> str:
        asked = {"q": q, "workflow": workflow, "how": how, "shown": shown}
        return server.page("done", found=lambda: server.done(**asked))

    @app.get("/done/list", response_class=HTMLResponse)
    def done_list(
        q: str = "",
        workflow: str = "",
        how: str = "",
        after: AfterCard = "",
        shown: Shown = done.PART,
    ) -> HTMLResponse:
        found = server.done(q=q, workflow=workflow, how=how, after=after, shown=shown)
        return listed("done", found, "/done", q=found["q"], workflow=workflow, how=how)

    @app.get("/archive", response_class=HTMLResponse)
    def archive(q: str = "") -> str:
        return server.archive(q.strip())

    @app.post("/api/paper", status_code=202)
    def write_paper() -> dict[str, bool]:
        return {"started": server.start_paper()}

    @app.post("/api/paper/schedule")
    def schedule(at: Annotated[str, Body(embed=True)]) -> dict[str, str]:
        try:
            server.schedule(at)
        except ValueError as error:
            raise HTTPException(400, "Give a time such as 07:00") from error
        return {"at": server.every}

    @app.post("/api/pause")
    def pause_t3rig() -> dict[str, Any]:
        server.pause()
        return {"paused": server.shown()[1]}

    @app.post("/api/resume")
    def resume_t3rig() -> dict[str, Any]:
        server.resume()
        return {"paused": server.shown()[1]}

    @app.post("/api/sign-in/renew", response_class=PlainTextResponse)
    def renew_sign_in(key: Annotated[str, Body(embed=True)]) -> str:
        """The key is the sign-in that the page showed. A level that a request names is ignored."""
        try:
            return server.renew(key)
        except T3Error as error:
            raise HTTPException(502, str(error)) from error

    @app.post("/api/devices/remove")
    def remove_device(id: Annotated[int, Body(embed=True)]) -> dict[str, bool]:
        server.devices.remove(id)
        server.announce()  # Its streams then see that they've ended.
        return {"removed": True}

    app.include_router(moves(server))
    app.include_router(pages(server))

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
        device, began = request.scope.get("device"), monotonic()

        async def ended() -> bool:
            if device is not None:  # An open page counts as use.
                if monotonic() - began > STREAM_SECONDS:
                    return True
                if not await asyncio.to_thread(server.devices.use, device):
                    return True
            return await request.is_disconnected()

        return StreamingResponse(
            server.stream(ended, card),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    return app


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
