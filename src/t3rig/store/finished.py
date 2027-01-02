"""The copies t3rig keeps of finished cards and of merge requests, for its pages to read. They never
change the tracker, start work or count as an approval.

`follow` runs at the end of each poll and asks no service for anything. `keep_requests` keeps what
the page of merge requests was told anyway. `fill` runs beside the polls: it gets a finished card's
comments, and once the merge requests from before t3rig kept them.
"""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from t3rig.services import repo_address
from t3rig.services.boards import Card, MergeRequest, Missing
from t3rig.store.state import database, storable

if TYPE_CHECKING:
    from t3rig.work.scheduler import Scheduler

HOW = {  # How a card ended, in words.
    "live": "Live",
    "merged": "Merged",
    "done": "Done",
    "moved": "Moved to Done by a person",
    "closed": "Closed by a person",
    "away": "Taken off the board by a person",
    "unknown": "Closed",  # Before t3rig kept copies, and nothing says by whom.
}
FEW = 5  # How many cards are filled in at a time,
PAGES = 2  # and how many pages of merge requests.
GAP = timedelta(minutes=10)  # So long without a list of them, and some may have ended unseen.
LONGEST = 60  # Minutes between two tries to get what's missing. The first wait is one.
GONE = "the tracker doesn't have it any more"


@dataclass(frozen=True)
class Ending:
    """A card has ended. `card` is as it was last seen."""

    card: Card
    how: str
    at: str
    request: str | None = None  # The link to its merge request, if t3rig knows it.


def utc(moment: str | datetime) -> str:
    """The time as it's kept, so that times from everywhere sort as text."""
    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment)
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def rows(db: sqlite3.Connection, query: str, values: Iterable[Any] = ()) -> list[dict[str, Any]]:
    found = db.execute(query, tuple(values))
    names = [column[0] for column in found.description]
    return [dict(zip(names, row, strict=True)) for row in found]


def put(db: sqlite3.Connection, table: str, key: str, fields: dict[str, Any]) -> None:
    """Add this row, or change these fields of the one with its key. The names are never from
    outside."""
    changes = ", ".join(f"{name} = excluded.{name}" for name in fields if name != key)
    db.execute(
        f"INSERT INTO {table} ({', '.join(fields)}) VALUES (?{', ?' * (len(fields) - 1)}) "
        f"ON CONFLICT ({key}) DO UPDATE SET {changes}",
        [storable(value) for value in fields.values()],
    )


# At the end of each poll.


def follow(scheduler: "Scheduler") -> None:
    """Keep every card that has ended since the last poll: those t3rig finished, which it noted in
    `scheduler.ended`, and those a person closed or took away. One that came and went while the
    polls failed is known from its steps alone. Paging can skip a card, so a missing one counts
    from the second poll on."""
    at = utc(scheduler.clock())
    ended, held = dict(scheduler.ended), set()
    with database(scheduler.path) as db:
        seen = {row["card"]: row for row in rows(db, "SELECT * FROM open_cards")}
        kept = {card for (card,) in db.execute("SELECT card FROM finished_cards")}
        last = {row["card"]: row for row in rows(db, LAST_STEPS)}
        for card_id, note in ended.items():
            card = scheduler.cards.get(card_id) or last_seen(seen.get(card_id), last.get(card_id))
            if card:
                keep(scheduler, db, Ending(card, note["how"], utc(note["at"]), note["request"]))
            if note["how"] in {"live", "merged"} and seen.pop(card_id, None):  # It's closed.
                db.execute("DELETE FROM open_cards WHERE card = ?", (card_id,))
        for card_id, was in seen.items():
            card = scheduler.cards.get(card_id)
            if card is None and not was["missed"]:
                db.execute("UPDATE open_cards SET missed = 1 WHERE card = ?", (card_id,))
            elif card_id in ended:
                continue
            elif card_id in scheduler.runs:
                if card and card.state in {None, "done"}:
                    held.add(card_id)  # Its work is still being stopped. Look again after that.
            elif card is None:
                if was["state"] != "done" or card_id not in kept:
                    keep(scheduler, db, Ending(last_seen(was), "closed", at))
                db.execute("DELETE FROM open_cards WHERE card = ?", (card_id,))
            elif not card.conflict and card.state != was["state"]:
                if card.state == "done":
                    keep(scheduler, db, Ending(card, "moved", at))
                elif card.state is None and was["state"] != "done" and card_id in last:
                    keep(scheduler, db, Ending(card, "away", at))
        for card in scheduler.cards.values():
            if card.id not in held:
                note_open(db, card, seen.get(card.id), card.id in ended)
        gone = last.keys() - kept - ended.keys() - seen.keys() - scheduler.runs.keys()
        for card_id in gone & scheduler.cards.keys():
            if scheduler.cards[card_id].state == "done":
                how = "done" if last[card_id]["result"] == "done" else "moved"
                end = utc(last[card_id]["ended"])
                keep(scheduler, db, Ending(scheduler.cards[card_id], how, end))
        gone -= scheduler.cards.keys()
        for card_id in gone & scheduler.unseen:
            end = utc(last[card_id]["ended"])
            keep(scheduler, db, Ending(last_seen(None, last[card_id]), "closed", end))
    scheduler.unseen = gone
    if ended:  # Only now, so that a failure is tried again.
        for card_id in ended:
            del scheduler.ended[card_id]
        scheduler.save()


# Each card's last step.
LAST_STEPS = """SELECT card, title, url, result, ended FROM steps
    WHERE id IN (SELECT max(id) FROM steps GROUP BY card)"""


def by_t3rig(scheduler: "Scheduler") -> str:
    return "live" if scheduler.project.go_live else "merged"


def last_seen(was: dict[str, Any] | None, step: dict[str, Any] | None = None) -> Card | None:
    """The card as the last poll had it, or with what its last step says. Its body is then None,
    and `fill` asks the tracker for the rest."""
    if was:
        labels = frozenset(json.loads(was["labels"]))
        return Card(was["card"], was["title"], was["body"], was["url"], labels, was["state"])
    if step:
        return Card(step["card"], step["title"] or "", None, step["url"] or "", frozenset(), None)
    return None


def note_open(
    db: sqlite3.Connection, card: Card, was: dict[str, Any] | None, finished: bool
) -> None:
    """Keep how an open card looks now. One in two columns has no state, so the old one stays."""
    if finished and was is None:
        return  # t3rig has just closed it, and the tracker still listed it.
    state = was["state"] if was and card.conflict else card.state
    labels = json.dumps(sorted(card.labels))
    about = {"card": card.id, "state": state, "title": card.title, "url": card.url}
    about = {key: storable(value) for key, value in about.items()}
    about |= {"body": storable(card.body), "labels": storable(labels), "missed": 0}
    if about != was:
        put(db, "open_cards", "card", about)


def own_labels(scheduler: "Scheduler", card: Card) -> str:
    """Its labels as they're kept: without those of the columns."""
    return json.dumps(sorted(card.labels - set(scheduler.project.tracker.states.values())))


def keep(scheduler: "Scheduler", db: sqlite3.Connection, end: Ending) -> None:
    """Keep a copy of this card, in place of an earlier one. `fill` adds its comments."""
    card = end.card
    chosen = sorted(x for x in card.labels if x.startswith(("workflow::", "task::")))
    step = db.execute(
        "SELECT workflow FROM steps WHERE card = ? ORDER BY id DESC LIMIT 1", (card.id,)
    ).fetchone()
    copy = {
        "card": card.id,
        "title": card.title,
        "url": card.url,
        "body": card.body,
        "labels": own_labels(scheduler, card),
        "comments": None,
        "workflow": (step and step[0]) or next(iter(chosen), ""),
        "how": end.how,
        "ended": end.at,
        "request": end.request,
        "filled": 0,  # 1 if it ended before t3rig kept copies.
        "copied": None,
        "again": "",  # At once.
        "tries": 0,
        "problem": "",
    }
    put(db, "finished_cards", "card", copy | {"changed": changed()})
    if end.request and end.how in {"live", "merged"}:
        # What else there is to know of it comes from the code host.
        db.execute(
            """INSERT INTO merge_requests
            (url, iid, title, card, state, ended, live, wanted, changed)
            VALUES (?, ?, ?, ?, 'merged', ?, ?, 1, ?)
            ON CONFLICT (url) DO UPDATE SET live = excluded.live, changed = excluded.changed""",
            (
                *(end.request, scheduler.closed.get(card.id), storable(card.title), card.id),
                *(end.at, end.how == "live", changed()),
            ),
        )


def changed() -> float:
    return datetime.now(UTC).timestamp()


def former(state: Path, card_id: str) -> dict[str, Any] | None:
    """The `title` and the `comments` of a card from the tracker before this one, None and empty
    without a copy of it. None if it isn't one. Today's tracker can have something else with its
    number, so it's never asked about such a card."""
    with database(state) as db:
        query = """SELECT title, comments FROM former_cards LEFT JOIN finished_cards USING (card)
            WHERE card = ?"""
        found = rows(db, query, (card_id,))
    return found[0] | {"comments": json.loads(found[0]["comments"] or "[]")} if found else None


# The merge requests. Their `iid` is as `named` gives it.


def named(scheduler: "Scheduler", requests: list[MergeRequest]) -> list[MergeRequest]:
    """What the code host gave, with each `iid` as `Scheduler.named` has it."""
    return [replace(request, iid=str(scheduler.named(request.iid))) for request in requests]


def keep_requests(scheduler: "Scheduler", requests: list[MergeRequest]) -> None:
    """Keep what the code host just listed: every open one, and the last ones that ended. One that
    was open and isn't listed any more ended unseen, so `fill` looks for it. After a `GAP`, more
    may have ended than were listed, or come and gone, so `fill` reads the newest ones too."""
    moment = scheduler.clock()
    if scheduler.last_listing is None or moment - scheduler.last_listing > GAP:
        scheduler.unread = True
    scheduler.last_listing = moment
    with database(scheduler.path) as db:
        write_requests(scheduler, db, requests)
        for request in requests:
            if request.state == "opened":
                state = {"url": request.url, "sha": request.sha, "ended": 0}
                state |= {"pipeline": request.pipeline, "size": json.dumps(request.size)}
                state["checks"] = json.dumps([asdict(check) for check in request.checks])
                put(db, "request_states", "url", state)
        listed = json.dumps([request.url for request in requests])
        db.execute(
            """UPDATE merge_requests SET wanted = 1 WHERE state = 'opened' AND NOT wanted
            AND url NOT IN (SELECT value FROM json_each(?))""",
            (listed,),
        )


def end_state(db: sqlite3.Connection, request: MergeRequest) -> None:
    """This merge request has ended. What was kept of it stays only if it's of the same commit: it
    can have got another one since it was last listed as open. Not every list has its checks or its
    size, so what one of them lacks can come with a later one."""
    found = rows(db, "SELECT * FROM request_states WHERE url = ?", (request.url,))
    if not found and not request.size:
        return
    was = found[0] if found and request.sha and found[0]["sha"] == request.sha else {}
    now = {"url": request.url, "sha": request.sha, "ended": 1}
    now["pipeline"] = request.pipeline or was.get("pipeline")
    now["checks"] = was.get("checks") or ("[]" if request.pipeline else None)
    now["size"] = json.dumps(request.size) if request.size else was.get("size")
    if [now] != found:
        put(db, "request_states", "url", now)


def last_state(state: Path, url: str, merged: bool) -> dict[str, Any] | None:
    """The checks and the size of this merge request, or None. Once it was `merged`, what was kept
    counts only when the code host has said which commit that was."""
    with database(state) as db:
        found = rows(db, "SELECT * FROM request_states WHERE url = ?", (url,))
    if not found or merged and not found[0]["ended"]:
        return None
    return found[0] | {key: json.loads(found[0][key] or "null") for key in ("checks", "size")}


def write_requests(
    scheduler: "Scheduler", db: sqlite3.Connection, requests: list[MergeRequest]
) -> None:
    known = scheduler.cards.keys() | scheduler.runs.keys() | scheduler.closed.keys()
    tables = ("steps", "open_cards", "finished_cards")
    known |= {i for table in tables for (i,) in db.execute(f"SELECT card FROM {table}")}
    for request in requests:
        ended = {"merged": request.merged, "closed": request.closed}.get(request.state)
        found = {
            "url": request.url,
            "iid": request.iid,
            "title": storable(request.title),
            "card": request.card(known),
            "branch": storable(request.branch),
            "state": request.state,
            "opened": utc(request.opened) if request.opened else None,
            "ended": utc(ended) if ended else None,
            "wanted": 0,
        }
        if request.state != "opened":
            end_state(db, request)
        was = rows(db, "SELECT * FROM merge_requests WHERE url = ?", (request.url,))
        if not was or found.items() - was[0].items():
            put(db, "merge_requests", "url", found | {"changed": changed()})


# Beside the polls.


def fill(scheduler: "Scheduler") -> bool:
    """Get some of what's missing from the tracker and the code host, and say whether anything
    changed. What can't be had now is tried again later, after a longer wait each time."""
    found = fill_requests(scheduler) if scheduler.project.merge_requests else False
    with database(scheduler.path) as db:
        waiting = rows(
            db,
            """SELECT * FROM finished_cards WHERE again IS NOT NULL AND again <= ?
            ORDER BY again, ended DESC LIMIT ?""",
            (utc(scheduler.clock()), FEW),
        )
    for copy in waiting:
        if scheduler.stopping.is_set():
            break
        found = True
        if not fill_card(scheduler, copy):
            break  # The next one would most likely fail too, and can take as long.
    return found


def later(scheduler: "Scheduler", tries: int) -> str:
    return utc(scheduler.clock() + timedelta(minutes=min(2**tries, LONGEST)))


def fill_card(scheduler: "Scheduler", copy: dict[str, Any]) -> bool:
    """Ask the tracker for what this copy is missing. False if that failed."""
    board, card_id, new = scheduler.board, copy["card"], {}
    try:
        try:
            labels = frozenset(json.loads(copy["labels"]))
            card = Card(card_id, copy["title"], copy["body"] or "", copy["url"], labels, None)
            if copy["body"] is None:
                card = board.card(card_id)
                new |= {"title": card.title, "url": card.url, "body": card.body}
                new["labels"] = own_labels(scheduler, card)
            said = [
                {"id": i, "url": board.comment_url(card, i), "text": text}
                for i, text in board.comments(card_id)
            ]
            new |= {"comments": json.dumps(said), "problem": "", "again": None}
        except Missing:
            new |= {"problem": GONE, "again": None}
        new["copied"] = utc(scheduler.clock())
    except Exception as error:  # Also an odd answer. The rest of the copy is still right.
        new |= {"problem": str(error) or repr(error), "again": later(scheduler, copy["tries"])}
        new["tries"] = copy["tries"] + 1
    with database(scheduler.path) as db:
        names = ", ".join(f"{name} = ?" for name in [*new, "changed"])
        db.execute(  # Unless the card was finished once more meanwhile.
            f"UPDATE finished_cards SET {names} WHERE card = ? AND ended = ? AND how = ?",
            [*map(storable, new.values()), changed(), card_id, copy["ended"], copy["how"]],
        )
    return "tries" not in new


def progress(db: sqlite3.Connection, scheduler: "Scheduler") -> dict[str, Any]:
    """How far this code host's merge requests were read: the next `page`, when the first one was
    (`began`), whether all were read once (`done`), when the last whole reading began (`upto`), and
    since a failure, `tries`, `again` and `problem`."""
    host = (repo_address(scheduler.project.code_host),)
    found = db.execute("SELECT progress FROM filling WHERE host = ?", host).fetchone()
    return json.loads(found[0]) if found else {"page": 1, "done": False}


def fill_requests(scheduler: "Scheduler") -> bool:
    """Read the merge requests from before, once and a few pages at a time. Later, read back again
    if some may have ended unseen: to where the last reading began, and until all `wanted` are
    found."""
    wanted = "SELECT count(*) FROM merge_requests WHERE wanted"
    changes = False
    for _ in range(PAGES):
        with database(scheduler.path) as db:
            at = progress(db, scheduler)
            (missing,) = db.execute(wanted).fetchone()
        waits = at.get("again", "") > utc(scheduler.clock())
        nothing = at["done"] and at["page"] == 1 and not missing and not scheduler.unread
        if nothing or waits or scheduler.stopping.is_set():
            break
        changes, page, over = True, at["page"], False
        began, upto = at.get("began"), at.get("upto", "")
        if page == 1:  # An hour less, since the code host's clock can differ.
            began = utc(scheduler.clock() - timedelta(hours=1))
        try:
            requests = named(scheduler, scheduler.code.every_merge_request(page))
        except Exception as error:
            tries = at.get("tries", 0)
            at |= {"tries": tries + 1, "again": later(scheduler, tries)}
            at["problem"] = str(error) or repr(error)
        else:
            at = {"page": page + 1, "done": at["done"], "began": began, "upto": upto}
            over = not requests
            if page == 1:
                scheduler.unread = False
        with database(scheduler.path) as db:
            if "problem" not in at:
                write_requests(scheduler, db, requests)
            (missing,) = db.execute(wanted).fetchone()
            if over:  # All were read, so nothing can say what became of the rest.
                db.execute(
                    """UPDATE merge_requests SET wanted = 0, changed = ?,
                    state = iif(state = 'opened', 'unknown', state) WHERE wanted""",
                    (changed(),),
                )
            if "problem" not in at:
                known = any(r.opened and utc(r.opened) < upto for r in requests)
                if over or (at["done"] and not missing and known):
                    at = {"page": 1, "done": True, "upto": began}
            about = {"host": repo_address(scheduler.project.code_host), "progress": json.dumps(at)}
            put(db, "filling", "host", about)
        if "problem" in at:
            break
    return changes


def look(scheduler: "Scheduler") -> None:
    """List the merge requests as the pages do, for a t3rig without them."""
    if scheduler.project.merge_requests:
        keep_requests(scheduler, named(scheduler, scheduler.code.merge_requests()))


def keep_filling(scheduler: "Scheduler", interval: float) -> None:
    """`fill` for a t3rig without pages, in a thread of its own."""
    said, due = "", scheduler.clock()
    while not scheduler.stopping.wait(interval):
        try:
            fill(scheduler)
            if scheduler.clock() >= due:
                due = scheduler.clock() + timedelta(minutes=LONGEST)
                look(scheduler)
            said = ""
        except Exception as error:
            if said != str(error):
                scheduler.out(f"Couldn't fill in the finished cards, will retry: {error}")
            said = str(error)
