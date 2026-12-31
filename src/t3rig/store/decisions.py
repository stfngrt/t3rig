"""What the operator decided, and what the lead answered for them, each with a number that stays.

An answer to a question is read from `questions`, and here it only has its number. Only what the
lead wrote down with `t3rig decide` (`written`) can be corrected or removed: the agents acted on
the rest."""

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from t3rig.store.finished import changed, rows, utc
from t3rig.store.state import database, storable
from t3rig.t3.threads import TaskError

# Each with the newest one that replaced it.
EVERY = """SELECT *, (SELECT max(id) FROM decisions AS newer
    WHERE newer.replaces = decisions.id AND newer.removed IS NULL) AS replaced_by FROM decisions"""
# The newest one that replaced a question's answer.
REPLACED = """(SELECT max(newer.id) FROM decisions AS old JOIN decisions AS newer
    ON newer.replaces = old.id AND newer.removed IS NULL WHERE old.question = questions.id)"""
# Answers and objections without a decision, in the order they were given.
MISSING = """SELECT answered, 0, id FROM questions WHERE answered IS NOT NULL
    AND id NOT IN (SELECT question FROM decisions WHERE question IS NOT NULL)
    UNION ALL SELECT objected, 1, id FROM questions WHERE objected IS NOT NULL
    AND id NOT IN (SELECT objection FROM decisions WHERE objection IS NOT NULL) ORDER BY 1, 2, 3"""


# Recorded by itself.


def _add(db: sqlite3.Connection, fields: dict[str, Any]) -> int:
    fields = fields | {"changed": changed()}
    query = f"INSERT INTO decisions ({', '.join(fields)}) VALUES (?{', ?' * (len(fields) - 1)})"
    return db.execute(query, [storable(value) for value in fields.values()]).lastrowid


def _question(db: sqlite3.Connection, question: int) -> dict[str, Any]:
    if not (found := rows(db, "SELECT * FROM questions WHERE id = ?", (str(question),))):
        raise TaskError(f"there's no question with the id {question}")
    return found[0]


def _thread(db: sqlite3.Connection, row: dict[str, Any]) -> str | None:
    """The link to a question's thread. t3rig only knows the id of the lead's, whose link is like
    that of any step's."""
    if row["link"] or not row["thread"]:
        return row["link"]
    known = "SELECT link, thread FROM steps WHERE link <> '' AND thread <> '' ORDER BY id DESC"
    link, other = db.execute(known).fetchone() or ("", "")
    start = link.removesuffix(quote(other, safe=""))
    return start + quote(row["thread"], safe="") if start != link else None


def of_answer(db: sqlite3.Connection, question: int) -> int:
    """The number of the decision that this question's answer is. It gets one if it has none."""
    known = db.execute("SELECT id FROM decisions WHERE question = ?", (question,)).fetchone()
    if known:
        return known[0]
    row = _question(db, question)
    fields = {"whose": row["answered_by"], "at": row["answered"], "how": row["how"]}
    fields |= {"device": row["device"], "thread": _thread(db, row), "question": question}
    return _add(db, fields | {key: row[key] for key in ("card", "card_title")})


def of_objection(db: sqlite3.Connection, question: int, device: str | None = None) -> None:
    """The operator's objection to this answer is a decision too. It replaces the lead's, or what
    did that before an older t3rig took the objection."""
    row, replaced = _question(db, question), of_answer(db, question)
    while newer := _row(db, replaced)["replaced_by"]:
        replaced = newer
    fields = {"whose": "operator", "at": row["objected"], "how": "device" if device else "page"}
    fields |= {"device": device, "thread": _thread(db, row), "objection": question}
    fields |= {key: row[key] for key in ("card", "card_title")}
    _add(db, fields | {"replaces": replaced})


def record(state: Path, at: datetime, device: str | None, **fields: Any) -> None:
    """The operator decided something on the pages that answers no question."""
    fields |= {"whose": "operator", "at": utc(at), "how": "device" if device else "page"}
    with database(state) as db:
        _add(db, fields | {"device": device})


def fill(state: Path) -> None:
    """Give every answer and objection without a decision one: those from before there were any, and
    those that an older t3rig kept since."""
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        for _, objection, question in db.execute(MISSING).fetchall():
            (of_objection if objection else of_answer)(db, question)


# Written down by the lead.


def write(
    state: Path,
    at: datetime,
    what: str,
    said: str,
    because: str = "",
    card: tuple[str, str] | None = None,
    thread: str | None = None,
    question: int | None = None,
    replaces: int | None = None,
) -> int:
    """What `t3rig decide` does, and the decision's number. `card` is its id and title. The same
    once more changes nothing, also if it was removed since."""
    fields = {"what": " ".join(what.split()), "said": said.strip(), "because": because.strip()}
    if not fields["what"] or not fields["said"]:
        raise TaskError("say what was decided, and give the operator's own words with --said")
    if thread and not thread.startswith(("https://", "http://")):
        raise TaskError("--thread needs the thread's whole link")
    asked = json.dumps([fields, card and card[0], thread, question, replaces])
    fields |= {"replaces": replaces, "written": utc(at)}
    fields |= {"command": hashlib.sha256(asked.encode()).hexdigest()}
    fields |= {"thread": thread} if thread else {}
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        same = "SELECT id FROM decisions WHERE command = ?"
        if known := db.execute(same, (fields["command"],)).fetchone():
            return _known(db, known[0])["id"]
        if replaces is not None:
            old = _known(db, replaces)
            if old["replaced_by"]:
                raise TaskError(f"D{replaces} is replaced by D{old['replaced_by']} already")
        if question is None:
            about = {"card": card[0], "card_title": card[1]} if card else {}
            return _add(db, fields | about | {"whose": "operator", "at": utc(at), "how": "t3"})
        return _fill_in(db, question, fields, card)


def _fill_in(
    db: sqlite3.Connection, question: int, fields: dict[str, Any], card: tuple[str, str] | None
) -> int:
    row = _question(db, question)
    if row["how"] not in ("t3", "comment"):
        raise TaskError(
            f"question {question} has no answer from T3 or a comment, so there's nothing to fill in"
        )
    if card and card[0] != row["card"]:
        raise TaskError(f"question {question} is about another card, {row['card'] or 'none'}")
    number = of_answer(db, question)
    if (fields["replaces"] or 0) >= number:  # Or two could replace each other.
        raise TaskError(f"D{number} can only replace an earlier decision")
    if _known(db, number)["written"]:
        raise TaskError(f"question {question} is filled in already, as D{number}")
    _change(db, number, fields)
    return number


def _row(db: sqlite3.Connection, number: int) -> dict[str, Any] | None:
    # As text, since a number can be too long for SQLite's own.
    return next(iter(rows(db, f"{EVERY} WHERE id = ?", (str(number),))), None)


def _known(db: sqlite3.Connection, number: int) -> dict[str, Any]:
    """A decision that's still there."""
    if not (found := _row(db, number)):
        raise TaskError(f"there's no decision D{number}")
    if found["removed"]:
        raise TaskError(f"D{number} was removed")
    return found


def _change(db: sqlite3.Connection, number: int, fields: dict[str, Any]) -> None:
    fields = fields | {"changed": changed()}
    names = ", ".join(f"{name} = ?" for name in fields)
    values = [*map(storable, fields.values()), number]
    db.execute(f"UPDATE decisions SET {names} WHERE id = ?", values)


def _written(db: sqlite3.Connection, number: int) -> None:
    if not _known(db, number)["written"]:
        raise TaskError(f"D{number} was recorded by itself, so it stays as it is")


def correct(state: Path, number: int, what: str) -> None:
    """The operator corrects what the lead wrote down."""
    if not (what := " ".join(what.split())):
        raise TaskError("Write what was decided first")
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        _written(db, number)
        _change(db, number, {"what": what})


def remove(state: Path, number: int, at: datetime) -> None:
    """Empty an entry of the lead's. Its number stays used, also for its question."""
    gone = ("what", "said", "because", "card", "card_title", "thread", "replaces")
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        _written(db, number)
        _change(db, number, dict.fromkeys(gone) | {"removed": utc(at)})


# Read.


def read(state: Path, card: str | None = None) -> list[dict[str, Any]]:
    """All that weren't removed, or a card's, the newest first."""
    about, values = ("AND card = ?", (card,)) if card is not None else ("", ())
    query = f"{EVERY} WHERE removed IS NULL {about} ORDER BY at DESC, id DESC"
    with database(state) as db:
        return rows(db, query, values)


def one(state: Path, number: int) -> dict[str, Any] | None:
    """This one, also if it was removed."""
    with database(state) as db:
        return _row(db, number)


def mark(state: Path) -> float:
    """Changes with every decision."""
    with database(state) as db:
        return db.execute("SELECT max(changed) FROM decisions").fetchone()[0] or 0
