"""What the live pages show, and the loop of the scheduler behind them. The addresses are in app.py,
and serving.py runs it all."""

import asyncio
import re
import threading
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, suppress
from datetime import UTC, date, datetime, time
from functools import partial
from typing import Any
from urllib.parse import urlencode

from jinja2 import Environment, PackageLoader

from t3rig.config.project import APPROVE
from t3rig.config.settings import shown as brief
from t3rig.pages import decisions, done, merges, paper, result
from t3rig.pages.devices import Devices
from t3rig.pages.markdown import in_line, markdown
from t3rig.pages.snapshot import (
    about_sign_in,
    held,
    in_order,
    many,
    needing,
    rounds,
    snapshot,
    summary,
    urgent,
    what_runs,
    with_lead,
)
from t3rig.services import CODE_HOSTS, uploads
from t3rig.services.boards import Card, card_ref
from t3rig.store import decisions as kept_decisions
from t3rig.store import finished
from t3rig.store.state import load_state, save_state
from t3rig.t3.mcp import LOGIN, read_sign_in, renew
from t3rig.t3.t3 import T3Error
from t3rig.t3.threads import T3, TaskError
from t3rig.work import questions
from t3rig.work.pause import pause, read_pause, resume, when
from t3rig.work.prompts import QUESTIONS, unmarked
from t3rig.work.scheduler import LOOK_SECONDS, Scheduler, now

KEEPALIVE_SECONDS = 15
CHANGE_SECONDS = 60  # How long a stop waits for a change to a card: one call to a tracker.
POLL_SECONDS = 5  # And for a poll, meanwhile. What it doesn't finish, the next start takes up.
FRAGMENTS = {  # The parts of the pages that update by themselves, with their templates' folders.
    "pause": "shared",
    "summary": "board",
    "board": "board",
    "log": "board",
    "badge": "shared",
    "renew": "needs",
    "needs": "needs",
    "merges": "merges",
    "writing": "paper",
    "filling_cards": "done",
    "filling_requests": "merges",
    "asks": "needs",
    "filling_decisions": "decisions",
}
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


def short(text: str) -> str:
    """A text for a row in a list: plain, and with only the end of a card's or merge request's
    address, such as pull/72."""
    address = r"https?://[^\s/]+/\S+?/((?:pull|merge_requests|issues|work_items)/\d+)"
    return re.sub(address, r"\1", done.one_line(text))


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
        # Cards whose move to Ready failed and may have worked all the same, by id: each as it was
        # before, and what keeps the decision behind it.
        self.unsure: dict[str, tuple[Card, Callable[[], None]]] = {}
        self.tried: date | None = None  # The last day the paper was started because it was due.
        self.writing = False
        self.written = ""
        self.paper_error = ""
        self.version = 0
        self.wake: asyncio.Event | None = None
        self.changed = asyncio.Condition()
        # While going live, the main folder already has the next version's files. This one keeps the
        # templates it started with: all are read below, and never again.
        loader = PackageLoader("t3rig", "pages/templates")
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
        self.templates.filters["short"] = short
        self.templates.filters["unmarked"] = unmarked
        self.templates.filters["many"] = many
        self.templates.filters["brief"] = brief
        self.templates.globals["login"] = LOGIN
        self.templates.globals["what_runs"] = lambda choice: what_runs(scheduler.project, choice)
        self.templates.globals["address"] = address
        self.templates.globals["look"] = lambda: scheduler.project.look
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
                self.settle()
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

    def settle(self) -> None:
        """Keep the person's decisions whose move the tracker carried out without saying so."""
        for card_id, (before, keep) in list(self.unsure.items()):
            card = self.scheduler.cards.get(card_id)
            if card and card.conflict:
                continue
            del self.unsure[card_id]
            if card and card.state not in (before.state, None, "done"):
                keep()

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
        """Poll as soon as someone answered, passed on or objected, here or with a command. What
        the lead only wrote down is just shown."""
        path = self.scheduler.path
        seen = await asyncio.to_thread(questions.mark, path)
        decided = await asyncio.to_thread(kept_decisions.mark, path)
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            with suppress(TaskError):  # The next poll says what's wrong with the database.
                newest = await asyncio.to_thread(questions.mark, path)
                if newest != seen:
                    seen = newest
                    self.poll_soon()
                newest = await asyncio.to_thread(kept_decisions.mark, path)
                if newest != decided:
                    decided = newest
                    await self.notify()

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

    def result(self, card_id: str, copy: dict[str, Any] | None, request: str | None) -> dict | None:
        """What came of a card, with the link to its merge request. A finished one's is
        in its `copy`: its branch can have got another one since."""
        if copy:
            before = [
                r["url"] for r in copy["merge_requests"] if (r.get("opened") or "") <= copy["ended"]
            ]
            request = copy["request"] or next(iter(before), None)
        over = self.columns().get(card_id) != APPROVE
        merged = bool(copy) and copy["how"] in {"live", "merged"}
        return result.of(self.scheduler, card_id, request, over, merged)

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
        tracked = card["tracked"] if card else None
        listed = board.get("merge_requests") or {"open": [], "merged": []}
        rows = [r for r in listed["open"] + listed["merged"] if r["ref"] == card_ref(card_id)]
        request = next((r for r in rows if r["url"] == tracked), next(iter(rows), None))
        copy, state = self.copy(card_id), self.columns().get(card_id)
        url = tracked or (request["url"] if request else None)
        return {
            "card": card,
            "ref": card_ref(card_id),
            "column": column,
            "body": source.body if source else "",
            "request": request,
            "default": self.scheduler.project.default,
            "earlier": self.rounds(card_id, card and card["asked"]),
            "decisions": decisions.of_card(self.scheduler.path, card_id),
            "copy": copy,
            "result": self.result(card_id, copy, url)
            if copy or state in (APPROVE, "done")
            else None,
        }

    def fragment(self, name: str, card_id: str | None = None) -> str:
        """A card id selects the updating part of its own page or the board panel."""
        today = date.today().isoformat()
        board, paused = self.shown()
        sign_in = read_sign_in()
        about = about_sign_in(sign_in)
        working = [
            {"ref": card_ref(i), "link": self.scheduler.runs.get(i, {}).get("link")}
            for i in self.scheduler.working()
        ]
        folder = FRAGMENTS.get(name, "card")
        template = "card" if name == "panel" else name
        return self.templates.get_template(f"{folder}/_{template}.html").render(
            panel=name == "panel",
            parallel=self.scheduler.project.parallel,
            loaded=self.has_board(),
            card_id=card_id,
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
            choices=self.scheduler.project.selectors,
            writing=self.writing,
            written=self.written,
            paper_error=self.paper_error,
            filling=done.filling(self.scheduler, self.columns())
            if name in ("filling_cards", "filling_requests")
            else None,
            decided=kept_decisions.mark(self.scheduler.path)
            if name == "filling_decisions"
            else None,
            fill_error=self.fill_error,
            has_today=today in paper.editions(self.scheduler.path)[:1],
            **(self.about(board, card_id) if card_id else {}),
        )

    def page(self, here: str, template: str | None = None, **values: Any) -> str:
        """`here` is the folder of its templates. `values` can have functions, for what has to be as
        new as the fragments at least. Then an open page loads it again if it changes meanwhile."""
        fragments = {name: self.fragment(name) for name in FRAGMENTS}
        values = {key: value() if callable(value) else value for key, value in values.items()}
        project = self.board["project"]
        return self.templates.get_template(f"{here}/{template or here}.html").render(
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
            decided = decisions.of_card(self.scheduler.path, card_id)
            earlier = self.rounds(card_id)
            about = {"earlier": earlier, "decisions": decided}
            about["result"] = self.result(card_id, copy, None)
            return self.page("card", "finished", copy=copy, **about)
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

    def decisions(self, **asked: Any) -> dict[str, Any]:
        return decisions.shown(self.scheduler.path, **asked)

    def decision(self, number: int) -> tuple[str, bool]:
        """A decision's own page, and whether there's one with this number."""
        found = decisions.one(self.scheduler.path, number)
        html = self.page("decisions", "decision", decision=found, number=number)
        return html, found is not None

    def decision_row(self, number: int) -> str:
        """A decision in the list, opened."""
        found = decisions.one(self.scheduler.path, number)
        return self.templates.get_template("decisions/_decision.html").module.row(found, True)

    def rows(self, template: str, found: dict[str, Any]) -> str:
        """The part of a list that a page asks for by itself, with the new number of hits."""
        return self.templates.get_template(template).render(found=found, alone=True)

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
        return self.templates.get_template("card/_comments.html").render(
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
        self, ended: Callable[[], Awaitable[bool]], card_id: str | None = None, panel: bool = False
    ) -> AsyncIterator[str]:
        """Server-sent events: each fragment that changed, and a keepalive when nothing did. With
        `card_id`, that card's page gets its own one too."""
        # The board already has its stream. Only subscribe to the open card alongside it.
        names = ["panel"] if panel and card_id else [*FRAGMENTS, *(["card"] if card_id else [])]
        seen = None
        sent: dict[str, str] = {}
        while not self.closing and not await ended():
            if seen != self.version:
                seen = self.version
                for name in names:
                    if await ended():
                        return
                    if name in ("card", "panel", "needs") and not self.has_board():
                        continue  # An open page keeps its cards, and what's written to them.
                    html = self.fragment(name, card_id if name in ("card", "panel") else None)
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
