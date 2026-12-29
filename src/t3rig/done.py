"""Finished cards and merge requests as the pages show them: the lists of "Done" and "Merge
requests" with their search, and a finished card's own page. Everything is read from what
`finished.py` keeps, so no service is asked."""

import json
import re
from collections.abc import Collection, Mapping
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from t3rig.boards import MergeRequest, card_ref
from t3rig.finished import HOW, rows
from t3rig.merges import fate
from t3rig.scheduler import Scheduler, unmarked
from t3rig.state import database

PART = 50  # How many rows are loaded at a time,
MOST = 5000  # and at most at once.
LONGEST_SEARCH = 200
BEFORE, AFTER = 50, 110  # Characters around a word that was found.
EXCERPT = 280  # Characters of a long text that are shown before it's opened.
LONG = 1200  # A text with more is folded, and so is one with more lines than this.
LINES = 16
ENDED = "state IN ('merged', 'closed', 'unknown')"


def day_name(day: date, today: date) -> str:
    names = {today: "Today", today - timedelta(days=1): "Yesterday"}
    year = "" if day.year == today.year else f" {day.year}"
    return names.get(day) or f"{day:%A} {day.day} {day:%B}{year}"


def by_day(found: list[dict[str, Any]], previous: str | None) -> list[dict[str, Any]]:
    """The rows in groups by the day they `ended`, on this machine's clock. A group has no `day`
    if it goes on from the row before these, which ended at `previous`."""

    def local(moment: str | None) -> date | None:
        return datetime.fromisoformat(moment).astimezone().date() if moment else None

    today, groups = date.today(), []
    last = local(previous) if previous else ...
    for row in found:
        if (day := local(row["ended"])) != last:
            unknown = "Just now" if row.get("state") == "opened" else "Nobody knows when"
            groups.append({"day": day_name(day, today) if day else unknown, "rows": []})
        elif not groups:
            groups.append({"day": "", "rows": []})
        groups[-1]["rows"].append(row)
        last = day
    return groups


def one_line(text: str) -> str:
    """Markdown as plain text on one line, for an excerpt."""
    text = re.sub(r"(?m)^[\s|:-]+$", "", text)  # The line below a table's head.
    text = re.sub(r"(?m)^#+\s+(.*\w)\s*$", r"\1:", text)
    text = re.sub(r"(?m)^\s*(?:[>*+-]+\s|\d+\.\s)|\|", " ", text)
    return " ".join(re.sub(r"\*\*|`", "", text).split())


def folded(text: str) -> dict[str, Any]:
    """A text for a page, with an `excerpt` if it's long enough to be folded."""
    text = unmarked(text).strip()
    long = len(text) > LONG or text.count("\n") >= LINES
    plain = one_line(text) if long else ""
    cut = plain if len(plain) <= EXCERPT else plain[:EXCERPT].rsplit(" ", 1)[0] + "…"
    return {"text": text, "excerpt": cut}


# The search.


def around(text: str, words: re.Pattern[str]) -> list[tuple[str, bool]]:
    """The text in pieces, each with whether it's one of the words."""
    pieces, end = [], 0
    for hit in words.finditer(text):
        pieces += [(text[end : hit.start()], False), (hit[0], True)]
        end = hit.end()
    return [piece for piece in [*pieces, (text[end:], False)] if piece[0]]


def excerpt(text: str, words: re.Pattern[str]) -> list[tuple[str, bool]]:
    """The place in a text where one of the words is."""
    plain = one_line(text)
    text = plain if words.search(plain) else " ".join(text.split())  # It may be in the marks.
    hit = words.search(text)
    start = max(0, hit.start() - BEFORE) if hit else 0
    end = (hit.end() if hit else 0) + AFTER
    start = text.find(" ", start, hit.start()) + 1 or start if start and hit else start
    if end < len(text):
        end = max(end - AFTER, text.rfind(" ", 0, end))
    cut = ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
    return around(cut, words)


def search(state: Path, text: str) -> list[dict[str, Any]]:
    """The finished cards that have each of these words in the title, the description, a step's
    text or their number, the last one first. Each says where the first one was found that isn't
    in the title. Without words, all of them."""
    words = text.casefold().split()
    with database(state) as db:
        cards = rows(
            db,
            f"""SELECT card, title, workflow, how, ended, request{", body" if words else ""}
            FROM finished_cards ORDER BY ended DESC, card DESC""",
        )
        steps: dict[str, list[tuple[str, str]]] = {}
        if words:
            for card, task, said in db.execute(
                """SELECT card, task, text FROM steps
                WHERE card IN (SELECT card FROM finished_cards) ORDER BY id DESC"""
            ):
                steps.setdefault(card, []).append((task, said or ""))
    if not words:
        return [card | {"pieces": [(card["title"], False)]} for card in cards]
    pattern = re.compile("|".join(map(re.escape, sorted(words, key=len, reverse=True))), re.I)
    found = []
    for card in cards:
        title, ref = card["title"].casefold(), card_ref(card["card"]).casefold()
        open_ = [word for word in words if word not in title and word not in (ref, ref[1:])]
        place = None
        if open_:
            texts = [("the description", card["body"] or "")]
            texts += [(f"what {task} said", said) for task, said in steps.get(card["card"], [])]
            texts = [(where, unmarked(said)) for where, said in texts]
            folds = [said.casefold() for _, said in texts]
            if not all(any(word in fold for fold in folds) for word in open_):
                continue
            where, said = next(t for t, f in zip(texts, folds, strict=True) if open_[0] in f)
            place = {"where": where, "pieces": excerpt(said, pattern)}
        del card["body"]
        found.append(card | {"pieces": around(card["title"], pattern), "place": place})
    return found


# The lists.


def requests_of(state: Path, cards: Collection[str]) -> dict[str, list[dict[str, Any]]]:
    """Each card's merge requests, the newest first."""
    with database(state) as db:
        found = rows(
            db,
            """SELECT * FROM merge_requests WHERE card IN (SELECT value FROM json_each(?))
            ORDER BY coalesce(opened, ended) DESC""",
            (json.dumps(list(cards)),),
        )
    of: dict[str, list[dict[str, Any]]] = {}
    for row in found:
        of.setdefault(row["card"], []).append(row)
    return of


def over(card: Mapping[str, Any], board: Mapping[str, str]) -> bool:
    """Whether a card with a copy is finished now. `board` is as in `cards`."""
    column = board.get(card["card"], "done")
    return column == "done" or (column == "" and card["how"] == "away")


def cards(
    scheduler: Scheduler,
    board: Mapping[str, str],
    q: str = "",
    workflow: str = "",
    how: str = "",
    after: str = "",
    shown: int = PART,
) -> dict[str, Any]:
    """What "Done" lists: this part of the finished cards. `board` has the column of each card
    that's open: one that was opened again isn't finished just now. `after` is the last row of the
    part before, by its `next`: rows can have been added above it since, so its number won't do."""

    state, q = scheduler.path, q.strip()[:LONGEST_SEARCH]
    every = [card for card in search(state, "") if over(card, board)]
    found = [card for card in search(state, q) if over(card, board)] if q else every
    found = [c for c in found if workflow in ("", c["workflow"] or "none")]
    found = [c for c in found if how in ("", c["how"])]
    last = tuple(after.split(" "))
    rest = [c for c in found if (c["ended"], c["card"]) < last] if after else found
    start, part = len(found) - len(rest), rest[: min(max(1, shown), MOST)]
    requests = requests_of(state, [card["card"] for card in part])
    for card in part:
        card["ref"] = card_ref(card["card"])
        card["said"] = HOW[card["how"]]
        mine = requests.get(card["card"], [])
        card["merge_request"] = next(
            (r for r in mine if r["url"] == card["request"]), next(iter(mine), None)
        )
        if card["merge_request"] is None and card["request"]:
            card["merge_request"] = {"url": card["request"], "state": ""}
    return {
        "groups": by_day(part, last[0] or None),
        "count": len(found),
        "every": len(every),
        "after": after,
        "end": start + len(part),
        "next": f"{part[-1]['ended']} {part[-1]['card']}" if part else "",
        "q": q,
        "workflow": workflow,
        "how": how,
        "workflows": sorted({card["workflow"] or "none" for card in every}),
        "hows": {key: text for key, text in HOW.items() if key in {c["how"] for c in every}},
        "part": PART,
    }


def requests(
    scheduler: Scheduler, pages: Collection[str], card: str = "", after: str = "", shown: int = PART
) -> dict[str, Any]:
    """The merge requests that have ended, the last one first: all of them, or a card's. `pages`
    has the cards with a page of their own, and `after` is as in `cards`."""
    runs, closed = dict(scheduler.runs), dict(scheduler.closed)
    # The poll can see a merge before the page that lists them does.
    over = {run["mr"]["iid"] for run in runs.values() if "live" in run} | set(closed.values())
    where = f"({ENDED} OR iid IN (SELECT value FROM json_each(?))) AND ? IN ('', card)"
    values = (json.dumps(sorted(over)), card)
    # What has just ended comes first, and what nobody knows the end of last.
    at = "CASE WHEN ended IS NULL AND state <> 'unknown' THEN '~' ELSE coalesce(ended, '') END"
    order = f"{at} DESC, coalesce(opened, '') DESC, url DESC"
    last = after.split(" ") if after else []
    rest = f"{where} AND ({at}, coalesce(opened, ''), url) < (?, ?, ?)" if after else where
    with database(scheduler.path) as db:
        (count,) = db.execute(
            f"SELECT count(*) FROM merge_requests WHERE {where}", values
        ).fetchone()
        (left,) = db.execute(
            f"SELECT count(*) FROM merge_requests WHERE {rest}", (*values, *last)
        ).fetchone()
        query = f"SELECT *, {at} AS place FROM merge_requests WHERE {rest} ORDER BY {order} LIMIT ?"
        part = rows(db, query, (*values, *last, min(max(1, shown), MOST)))
    end = part[-1] if part else {}
    for row in part:
        row["ref"] = card_ref(row["card"]) if row["card"] else ""
        row["page"] = f"/cards/{row['card']}" if row["card"] in pages else ""
        if row["state"] == "closed":
            row["label"], row["next"] = "Closed without merging", ""
        elif row["state"] == "unknown":
            row["label"], row["next"] = "Unknown", "t3rig can't find out how it ended"
        elif row["live"] and scheduler.project.go_live:
            row["label"], row["next"] = "Running", ""
        else:
            request = MergeRequest(row["iid"] or "", row["url"], "merged", "")
            row["label"], row["next"] = fate(scheduler, request, row["card"], None, runs, closed)
    return {
        "groups": by_day(part, last[0].strip("~") or None if last else None),
        "count": count,
        "after": after,
        "end": count - left + len(part),
        "next": f"{end['place']} {end['opened'] or ''} {end['url']}" if end else "",
        "card": card,
        "ref": card_ref(card),
        "part": PART,
    }


def filling(scheduler: Scheduler, board: Mapping[str, str]) -> dict[str, Any]:
    """What the lists are still missing: how many finished cards from before are to be filled in
    (`old`), how many copies couldn't be completed yet, with the newest reason, and whether the
    merge requests from before are still being read. `mark` tells whether the lists changed. `board`
    is as in `cards`: in the middle of a poll, a card can have its copy and still be open there."""
    with database(scheduler.path) as db:
        waiting = rows(
            db,
            "SELECT filled, problem FROM finished_cards WHERE again IS NOT NULL ORDER BY changed",
        )
        (newest,) = db.execute(
            f"""SELECT max(changed) FROM (SELECT max(changed) AS changed FROM finished_cards UNION
            SELECT max(changed) FROM merge_requests WHERE {ENDED})"""
        ).fetchone()
        copies = rows(db, "SELECT card, how FROM finished_cards ORDER BY card")
        code = scheduler.project.merge_requests and scheduler.project.code_host
        about = {"done": True}
        if code:
            query = "SELECT progress FROM filling WHERE host = ?"
            found = db.execute(query, (code.address,)).fetchone()
            about = json.loads(found[0]) if found else {"done": False}
    # Merges on their way, whose words in the list change without a new copy.
    going = ",".join(
        f"{i}:{run['state']}" for i, run in dict(scheduler.runs).items() if "live" in run
    )
    left_out = ",".join(copy["card"] for copy in copies if not over(copy, board))
    problems = [row["problem"] for row in waiting if row["problem"]]
    return {
        "old": sum(1 for row in waiting if row["filled"] and not row["problem"]),
        "failed": len(problems),
        "problem": problems[-1] if problems else "",
        "requests": not about["done"],
        "requests_problem": about.get("problem", ""),
        "mark": f"{newest or ''} {going} {left_out}".strip(),
    }


# A finished card's own page.


def kept(state: Path) -> dict[str, str]:
    """Each finished card's id, with its link in the tracker."""
    with database(state) as db:
        return dict(db.execute("SELECT card, url FROM finished_cards"))


def card(scheduler: Scheduler, card_id: str) -> dict[str, Any] | None:
    """All there is to read of a finished card, or None if there's no copy of it."""
    with database(scheduler.path) as db:
        found = rows(db, "SELECT * FROM finished_cards WHERE card = ?", (card_id,))
    if not found:
        return None
    copy = found[0]
    steps = scheduler.history.read(cards=[card_id])
    last = next((s for s in reversed(steps) if (s["text"] or "").strip()), None)
    mine = requests_of(scheduler.path, [card_id]).get(card_id, [])
    if copy["request"] and copy["request"] not in {request["url"] for request in mine}:
        mine.insert(0, {"url": copy["request"], "state": "", "title": ""})
    return copy | {
        "ref": card_ref(card_id),
        "said": HOW[copy["how"]],
        "labels": json.loads(copy["labels"]),
        "body": None if copy["body"] is None else folded(copy["body"]),
        "comments": [c | folded(c["text"]) for c in json.loads(copy["comments"] or "[]")],
        "unknown_comments": copy["comments"] is None,
        "steps": [step | {"said": folded(step["text"] or "")} for step in steps],
        "last": last and last | {"said": folded(last["text"])},
        "merge_requests": mine,
    }
