"""The decisions as the page "Decisions" and `t3rig decisions` show them. store/decisions.py keeps
them."""

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from t3rig.pages.done import LONGEST_SEARCH, MOST, PART, by_day, one_line
from t3rig.services.boards import card_ref
from t3rig.store import decisions
from t3rig.t3.threads import TaskError
from t3rig.work import questions

WHOSE = {"": "", "me": questions.OPERATOR, "lead": questions.LEAD}  # The filter on the page.
SOME = "https://", "http://", "\n"  # A text with one of these is shown formatted too, when opened.


def views(state: Path, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = {row["question"] or row["objection"] for row in found} - {None}
    asked = questions.by_id(state, ids)
    return [_view(row, asked.get(row["question"] or row["objection"])) for row in found]


def _view(row: dict[str, Any], question: dict[str, Any] | None) -> dict[str, Any]:
    """`asked` is the question it answers, or what it was about. `what` is on one line in a list,
    and `long` is what of it needs more. `body` is the text below the question, or a
    whole text that isn't in t3rig's form, if `asked` can't show all of it. `missing` is where it
    was answered, if nobody wrote down how."""
    asked = row["about"] or ""
    what, said, because = (row[key] or "" for key in ("what", "said", "because"))
    long, options, body = None, [], ""
    if question:
        asked, body = question["title"], question["body"] or ""
        if question["whole"]:
            asked = one_line(body)[: questions.TITLE]
            body = "" if asked == body.strip() else body
    if question and row["objection"]:
        what = question["objection"]
    elif question:
        if not row["written"]:
            what, said, because = (question[x] or "" for x in ("answer", "said", "reason"))
        options = questions.options(question)
        fits = [x["text"] for x in options if f"{what}\n\n".startswith(f"{x['text']}\n\n")]
        if fits:
            taken = max(fits, key=len)
            options = [option | {"taken": option["text"] == taken} for option in options]
            long = what[len(taken) :].strip()
            what = f"{taken} – {long}" if long else taken
    elif not what:  # What they wrote to a card.
        what, said = said, ""
    long = what if long is None else long
    missing = {"t3": "Answered in T3", "comment": "Answered in a comment"}.get(row["how"], "")
    return row | {
        "asked": asked,
        "body": body,
        "what": what,
        "long": long if any(x in long for x in SOME) else "",
        "said": said,
        "because": because,
        "options": options,
        "missing": "" if what else missing,
        "how": _how(row),
        "ref": card_ref(row["card"]) if row["card"] else "",
        "ended": row["at"],  # For `by_day`.
    }


def _how(row: dict[str, Any]) -> str:
    if row["whose"] == questions.LEAD:
        return "Answered by the lead"
    where = {"t3": "In T3", "comment": "In a comment", "device": f"On {row['device']}"}
    how = where.get(row["how"], "On t3rig’s pages")
    return f"{how}, written down by the lead" if row["written"] else how


def search(state: Path, text: str, card: str | None = None) -> list[dict[str, Any]]:
    """The decisions with each of these words in what was asked, said or decided, the reason or the
    card's title, or as their number or their card's."""
    words, found = text.casefold().split(), []
    for row in views(state, decisions.read(state, card)):
        keys = ("asked", "body", "what", "said", "because", "card_title")
        texts = "\n".join(row[key] or "" for key in keys).casefold()
        ref = row["ref"].casefold()
        numbers = (f"d{row['id']}", ref, ref.removeprefix("#"))
        if all(word in texts or word in numbers for word in words):
            found.append(row)
    return found


def shown(
    state: Path, q: str = "", by: str = "", after: str = "", shown: int = PART
) -> dict[str, Any]:
    """This part of the list. `after` is the last row of the part before, by its `next`."""
    q = q.strip()[:LONGEST_SEARCH]
    every = search(state, q) if q else decisions.read(state)
    of = {key: [d for d in every if whose in ("", d["whose"])] for key, whose in WHOSE.items()}
    found = rest = of.get(by, every)
    at, _, number = after.partition(" ")
    if after:
        rest = [d for d in found if (d["at"], d["id"]) < (at, int(number))]
    part = rest[: min(max(1, shown), MOST)]
    return {
        "groups": by_day(part if q else views(state, part), at or None),
        "count": len(found),
        "counts": {key: len(rows) for key, rows in of.items()},
        "after": after,
        "end": len(found) - len(rest) + len(part),
        "next": f"{part[-1]['at']} {part[-1]['id']}" if part else "",
        "q": q,
        "by": by,
        "part": PART,
    }


def of_card(state: Path, card: str) -> list[dict[str, Any]]:
    return views(state, decisions.read(state, card))


def one(state: Path, number: int) -> dict[str, Any] | None:
    found = decisions.one(state, number)
    return found and views(state, [found])[0]


# In words, for `t3rig decisions`.


def number(text: str) -> int | None:
    """The number in `D12`, or None if that's something else."""
    digits = text.strip().upper().removeprefix("D")
    return int(digits) if digits.isdecimal() and text.strip()[0] in "dD" else None


def listed(found: Iterable[dict[str, Any]]) -> str:
    """A short entry for each."""
    return "\n\n".join("\n".join(_entry(d, one_line)) for d in found)


def in_full(state: Path, wanted: int) -> str:
    d = one(state, wanted)
    if d is None:
        raise TaskError(f"there's no decision D{wanted}")
    if d["removed"]:
        return f"D{wanted} was removed."
    out = _entry(d, str)
    out += [f"  About the question: {d['body']}"] if d["body"] else []
    out += [f"  In their words: {d['said']}"] if d["said"] else []
    out += [f"  Because: {d['because']}"] if d["because"] else []
    out += [f"  Choice: {x['text']}{': ' + x['meaning'] if x['meaning'] else ''}"
            for x in d["options"]]  # fmt: skip
    out += [f"  Replaces D{d['replaces']}."] if d["replaces"] else []
    out += [f"  {d['how']}."]
    out += [f"  Card {d['ref']} {d['card_title'] or ''}".rstrip()] if d["ref"] else []
    out += [f"  Thread: {d['thread']}"] if d["thread"] else []
    return "\n".join(out)


def _entry(d: dict[str, Any], text: Any) -> list[str]:
    day = datetime.fromisoformat(d["at"]).astimezone()
    whose = "the lead, for the operator" if d["whose"] == questions.LEAD else "the operator"
    out = [f"D{d['id']}, {day.day} {day:%B %Y}, {whose}"]
    out += [f"  Question: {text(d['asked'])}"] if d["asked"] else []
    if d["what"]:
        out.append(f"  Decided: {text(d['what'])}")
    else:
        out.append(f"  {d['missing']}, and not written down yet. Question id: {d['question']}")
    return out + ([f"  Replaced by D{d['replaced_by']}."] if d["replaced_by"] else [])
