"""The questions agents and the lead ask, one by one: how they're read from a text, and who answered
them. Pages and commands only write here. The scheduler takes what's new from here to the card, the
agent and the lead, so that a stop at any moment loses nothing.

Everything an agent wrote is only text. `marked` is its hint at who should answer."""

import hashlib
import json
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from markdown_it import MarkdownIt

from t3rig.services.boards import card_ref
from t3rig.store import decisions
from t3rig.store.finished import changed, rows, utc
from t3rig.store.state import database, storable
from t3rig.t3.threads import MAX_MESSAGE, TaskError, cut, length

LEAD, OPERATOR = "lead", "operator"
FROM_LEAD = "From the lead"  # In place of a step, for the lead's own questions.
LEAD_SECONDS = 15 * 60  # Then a question goes from the lead to the operator by itself.
ROOM = 40_000  # Characters for one round's answers. T3 takes 120,000, and GitHub 65,536.
ACCEPT = "I accept the recommended answers"  # The one choice for a text not in the form.
FORM = """\
What I looked at, in a few sentences.

### Question 1: Should `spec` get 2 reviews?
For: operator, they'd notice it
Recommended: Yes, 2. The approved spec says so.
Choices:
- Yes, 2: a second look costs about 10 minutes for each spec
- No, keep 1: what the first look misses is found in the build

Any text that explains the question, as long as needed.

### Question 2: ..."""
HEADING = re.compile(r"Question (\d{1,6}): *(\S.*)")
# A heading or bold text that was probably meant as one.
NEARLY = re.compile(r"\s*(?:#{1,6}|\*\*|__)[\s*_#]*question\W*\d", re.I)
FIELD = re.compile(r"[*_]{0,2}(For|Recommended|Choices)[*_]{0,2}:[*_]{0,2}\s*(.*)")
ITEM = re.compile(r"(?:[-*+]|\d+[.)])\s+(\S.*)")
# A choice, and after a colon what it means. A colon in code is part of the choice.
MEANING = re.compile(r"((?:`[^`]*`|[^`])+?):\s+(\S.*)")
FEWEST, MOST = 2, 4  # Choices of a question that the lead passes on or asks itself.
TITLE = 300  # Characters of a question's title that fit on one line of a message.
SHORT = 700  # Characters of a question's text that are shown without opening it.
FOR_OPERATOR = re.compile(r"(?im)^\W*for\W+(?:the )?operator\b")
_PARSER = MarkdownIt("commonmark")


@dataclass(frozen=True)
class Question:
    number: int
    title: str
    recommended: str
    choices: tuple[str, ...] = ()
    body: str = ""
    marked: str = ""  # `LEAD` or `OPERATOR`, if the agent said so.
    marked_why: str = ""
    intro: str = ""  # What came before the round's first question.
    whole: bool = False  # The text wasn't in the form, so it's all here, as one question.


def read(text: str) -> list[Question]:
    """The questions in an agent's reply, or one with the whole text if any part of it isn't in
    the form: a mistake must never lose a question."""
    text = text.strip()
    marked = OPERATOR if FOR_OPERATOR.search(text) else ""
    return _in_form(text) or [Question(1, "", ACCEPT, body=text, marked=marked, whole=True)]


def read_own(text: str) -> list[Question]:
    """The lead's own questions. What isn't in the form is refused here: the lead can write it anew,
    and the operator's yes counts for exactly what a question says."""
    if not text.strip():
        raise TaskError(f"nothing was asked: give the questions on stdin, such as:\n\n{FORM}")
    if length(text) > ROOM:
        raise TaskError(f"that's {length(text):,} characters, and a round can have {ROOM:,}")
    found = _in_form(text.strip())
    if not found:
        raise TaskError(
            "nothing was asked: that isn't in the form. Each question needs a number of its own, a "
            f"recommendation and choices, such as:\n\n{FORM}"
        )
    for question in found:
        number, choices = question.number, question.choices
        if not FEWEST <= len(choices) <= MOST:
            raise TaskError(
                f"question {number} has {len(choices) or 'no'} choices, and the operator needs "
                f"{FEWEST} to {MOST}"
            )
        if len(options(vars(question) | {"lead_recommended": "", "lead_choices": []})) > len(
            choices
        ):
            raise TaskError(
                f"question {number} recommends none of its choices. Start `Recommended` with the "
                "exact words of one, before its colon"
            )
        if len(question.title) > TITLE:
            raise TaskError(f"the title of question {number} has more than {TITLE} characters")
    return found


def _in_form(text: str) -> list[Question] | None:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines, starts, code = text.split("\n"), {}, set()
    for token in _PARSER.parse(text):
        if token.type in {"fence", "code_block"}:
            first, end = token.map
            code.update(range(first, end))
            last = lines[end - 1].strip()
            closed = end - first > 1 and last and not last.strip(token.markup[:1])
            if token.type == "fence" and not closed:
                return None  # It has no end, so it can hide questions.
        elif token.type == "heading_open" and token.level == 0 and token.markup == "###":
            line = token.map[0]
            if found := HEADING.fullmatch(lines[line].removeprefix("###").strip()):
                starts[line] = found
    if not starts:
        return None
    if any(NEARLY.match(x) for i, x in enumerate(lines) if i not in starts and i not in code):
        return None
    found, places = [], sorted(starts)
    for start, end in zip(places, [*places[1:], len(lines)], strict=True):
        question = _question(starts[start], lines[start + 1 : end])
        if question is None or question.number in {q.number for q in found}:
            return None
        found.append(question)
    intro = "\n".join(lines[: places[0]]).strip()
    return [Question(**{**vars(found[0]), "intro": intro}), *found[1:]]


def _question(heading: re.Match[str], lines: list[str]) -> Question | None:
    fields: dict[str, str] = {}
    choices: list[str] = []
    at = 0
    while at < len(lines):
        if not lines[at].strip():
            at += 1
            continue
        found = FIELD.fullmatch(lines[at].strip())
        if not found or found[1] in fields:
            break
        name, value = found[1], [found[2]]
        at += 1
        if name == "Choices":
            if found[2]:
                return None  # They belong in a list.
            at, choices = _items(lines, at)
            choices = list(dict.fromkeys(choices))
            if not choices or len({named(choice)[0] for choice in choices}) < len(choices):
                return None  # Which one is meant has to be clear.
        else:
            while at < len(lines) and lines[at].strip() and not FIELD.fullmatch(lines[at].strip()):
                value.append(lines[at].strip())
                at += 1
        fields[name] = " ".join(value).strip()
    if not fields.get("Recommended"):
        return None
    who, _, why = fields.get("For", "").partition(",")
    who = who.strip(" .*_").casefold().removeprefix("the ")
    if who not in {"", LEAD, OPERATOR}:
        return None
    return Question(
        int(heading[1]),
        heading[2].strip(),
        fields["Recommended"],
        tuple(choices),
        "\n".join(lines[at:]).strip("\n").rstrip(),
        who,
        why.strip(),
    )


def _items(lines: list[str], at: int) -> tuple[int, list[str]]:
    """The list that begins here, and where it ends. An item can go on in indented lines."""
    items: list[str] = []
    while at < len(lines):
        line = lines[at]
        if found := ITEM.fullmatch(line.strip()) if not line.startswith("  ") else None:
            items.append(found[1])
        elif line.strip() and items and line.startswith(" ") and lines[at - 1].strip():
            items[-1] += " " + line.strip()
        elif line.strip():
            break
        at += 1
    return at, items


def named(choice: str) -> tuple[str, str]:
    """A choice's own words, and what it means for the operator, if it says so."""
    found = MEANING.fullmatch(choice)
    return (found[1].strip(), found[2].strip()) if found else (choice.strip(), "")


def options(question: dict[str, Any]) -> list[dict[str, Any]]:
    """What can be chosen as an answer, the recommended one first, with who recommends it (`by`)
    and why. A recommendation that starts with a choice's exact words means that choice. Any other
    is an option of its own: which one it means is never guessed. The lead's choices replace the
    agent's, and its recommendation stands above the agent's."""
    lead, own = question["lead_recommended"], question["lead_choices"]
    names = [named(choice) for choice in own or question["choices"]]
    found = [{"text": text, "meaning": more, "by": [], "why": ""} for text, more in names]
    for by, text in (("agent", question["recommended"]), (LEAD, lead)):
        if not text:
            continue
        same = [o for o in found if text.startswith(o["text"]) and _ends(text, len(o["text"]))]
        if same:
            option = max(same, key=lambda o: len(o["text"]))
            option["why"] = (
                text[len(option["text"]) :].lstrip(" \t.,;:–—-").rstrip() or option["why"]
            )
        elif by == "agent" and own and lead:
            continue
        else:
            option = {"text": text, "meaning": "", "by": [], "why": ""}
            found.append(option)
        option["by"].append(by)
    best = LEAD if lead else "agent"
    found = [option | {"recommended": best in option["by"]} for option in found]
    return sorted(found, key=lambda option: not option["recommended"])


def _ends(text: str, at: int) -> bool:
    """Whether a word ends here."""
    return at == len(text) or not text[at].isalnum() or not text[at - 1].isalnum()


def version(question: dict[str, Any]) -> str:
    """Stands for all that the operator decides by: the lead can still change some of it while it's
    on a page. Whom it's with isn't part of that."""
    keys = ("title", "body", "intro", "marked", "marked_why", "note")
    shown = [[question[key] or "" for key in keys], options(question)]
    return hashlib.sha256(json.dumps(shown).encode()).hexdigest()


def recommended(question: dict[str, Any]) -> str:
    return next(option["text"] for option in options(question) if option["recommended"])


# What's kept.

OPEN = "answered IS NULL AND over IS NULL"


def _shown(row: dict[str, Any]) -> dict[str, Any]:
    row["choices"] = json.loads(row["choices"])
    row["lead_choices"] = json.loads(row["lead_choices"] or "[]")
    row["undelivered"] = json.loads(row["undelivered"] or "[]")
    row["open"] = row["answered"] is None and row["over"] is None
    row["from_lead"] = row["attempt"] == LEAD
    return row


def _find(state: Path, where: str, *values: Any) -> list[dict[str, Any]]:
    with database(state) as db:
        query = f"SELECT *, {decisions.REPLACED} AS replaced_by FROM questions WHERE {where}"
        found = rows(db, query, values)
    return [_shown(row) for row in found]


def _keep(db: Any, about: dict[str, Any], questions: list[Question], at: datetime) -> None:
    """Add a round, with the next number for its card, attempt and step."""
    (last,) = db.execute(
        "SELECT max(round) FROM questions WHERE card = ? AND attempt = ? AND step = ?",
        (about["card"], about["attempt"], about["step"]),
    ).fetchone()
    for question in questions:
        row = about | vars(question)
        row |= {"choices": json.dumps(question.choices), "round": (last or 0) + 1}
        row |= {"asked": utc(at), "waited": 0, "changed": changed()}
        db.execute(
            f"INSERT INTO questions ({', '.join(row)}) VALUES (?{', ?' * (len(row) - 1)})",
            [storable(value) for value in row.values()],
        )


def ask(
    state: Path, about: dict[str, Any], questions: list[Question], at: datetime, led: bool
) -> list[dict[str, Any]]:
    """Keep a new round, once. `about` has its card, attempt, step, thread, link and turn."""
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        same = (about["card"], about["attempt"], about["turn"])
        known = "SELECT 1 FROM questions WHERE card = ? AND attempt = ? AND turn = ?"
        if not db.execute(known, same).fetchone():
            holder = {"holder": LEAD if led else OPERATOR, "holder_why": "" if led else "alone"}
            _keep(db, about | holder, questions, at)
        else:  # t3rig stopped before it had saved that this round is asked.
            db.execute(
                "UPDATE questions SET over = NULL WHERE card = ? AND attempt = ? AND turn = ?", same
            )
    return of_round(state, *same)


def of_round(state: Path, card: str, attempt: str | None, turn: str | None) -> list[dict[str, Any]]:
    """A round's questions, by number."""
    where = "card = ? AND attempt = ? AND turn = ? ORDER BY number"
    return _find(state, where, card, attempt, turn)


def of_card(state: Path, card: str) -> list[list[dict[str, Any]]]:
    """All of a card's rounds, the oldest first: its agents' and the lead's about it."""
    return _by_round(_find(state, "card = ? ORDER BY id", card))


def _by_round(found: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    rounds: dict[Any, list[dict[str, Any]]] = {}
    for row in found:
        rounds.setdefault((row["attempt"], row["turn"]), []).append(row)
    return [sorted(found, key=lambda row: row["number"]) for found in rounds.values()]


def still_open(state: Path) -> list[dict[str, Any]]:
    return _find(state, f"{OPEN} ORDER BY id")


def round_with(state: Path, question: int) -> list[dict[str, Any]]:
    """The whole round that this question is in, open or not."""
    if not (found := _find(state, "id = ?", question)):
        raise TaskError(f"there's no question with the id {question}")
    return of_round(state, *(found[0][key] for key in ("card", "attempt", "turn")))


def by_id(state: Path, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    where = "id IN (SELECT value FROM json_each(?))"
    return {row["id"]: row for row in _find(state, where, json.dumps(list(ids)))}


def objections(state: Path) -> list[dict[str, Any]]:
    """The answers with an objection that hasn't arrived everywhere."""
    return _find(state, "undelivered IS NOT NULL AND undelivered <> '[]' ORDER BY id")


def mark(state: Path) -> float:
    """Changes with every question, answer and objection."""
    with database(state) as db:
        return db.execute("SELECT max(changed) FROM questions").fetchone()[0] or 0


def _set(db: Any, question: int, fields: dict[str, Any], only: str = "1") -> bool:
    fields = fields | {"changed": changed()}
    names = ", ".join(f"{name} = ?" for name in fields)
    values = [*map(storable, fields.values()), question]
    return db.execute(f"UPDATE questions SET {names} WHERE id = ? AND {only}", values).rowcount == 1


def spend(state: Path, seconds: float, at: datetime, led: bool) -> None:
    """Count this time for the questions with the lead, and give the operator those that have been
    there for too long, or all of them without a lead."""
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        for row in rows(db, f"SELECT * FROM questions WHERE holder = 'lead' AND {OPEN}"):
            since = (at - datetime.fromisoformat(row["asked"])).total_seconds()
            waited = row["waited"] + max(0, min(seconds, since))
            db.execute("UPDATE questions SET waited = ? WHERE id = ?", (waited, row["id"]))
            if not led or waited >= LEAD_SECONDS:
                why = "late" if led else "alone"
                _set(db, row["id"], {"holder": OPERATOR, "holder_why": why})


def settle(state: Path, questions: Iterable[int], how: str, at: datetime) -> None:
    """The operator answered everything of these that's still open in one text, in T3 (`t3`) or in
    a comment on the card (`comment`)."""
    fields = {"answer": "", "answered_by": OPERATOR, "how": how, "answered": utc(at)}
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        for question in questions:
            if _set(db, question, fields, OPEN):
                decisions.of_answer(db, question)


def end_others(state: Path, asked: Collection[tuple[str, Any, Any]], at: datetime) -> None:
    """The open questions of any other round are no longer asked, such as when their card was taken
    away. `asked` has the card, attempt and turn of each round that is. The lead's own questions
    don't depend on a run."""
    for row in still_open(state):
        if not row["from_lead"] and (row["card"], row["attempt"], row["turn"]) not in asked:
            with database(state) as db:
                _set(db, row["id"], {"over": utc(at)}, OPEN)


def deliver(state: Path, questions: Iterable[int], *places: str) -> None:
    """These objections have arrived at these places."""
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        for question in questions:
            query = "SELECT undelivered FROM questions WHERE id = ?"
            left = json.loads(db.execute(query, (question,)).fetchone()[0] or "[]")
            left = json.dumps([place for place in left if place not in places])
            _set(db, question, {"undelivered": left})


# The lead's own questions.


def ask_as_lead(
    state: Path, about: dict[str, Any], questions: list[Question], placed: bool, at: datetime
) -> list[dict[str, Any]]:
    """Put a round of the lead's to the operator. `about` has the card, its title and its link, all
    empty without a card, and the lead's thread. `placed` is whether the card is in a column."""
    turn = uuid4().hex
    about = about | {"attempt": LEAD, "step": FROM_LEAD, "turn": turn, "holder": OPERATOR}
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        _keep(db, about, questions, at)
        db.execute("INSERT INTO lead_rounds (turn, placed) VALUES (?, ?)", (turn, placed))
    return of_round(state, about["card"], LEAD, turn)


def lead_open(state: Path) -> list[list[dict[str, Any]]]:
    """The lead's own rounds with an open question, whole, the oldest first."""
    where = f"attempt = '{LEAD}' AND turn IN (SELECT turn FROM questions WHERE {OPEN}) ORDER BY id"
    return _by_round(_find(state, where))


def lead_rounds(state: Path) -> list[dict[str, Any]]:
    """The lead's own rounds whose answers it hasn't got yet, each with its `questions`."""
    with database(state) as db:
        found = rows(db, "SELECT * FROM lead_rounds ORDER BY rowid")
    where = f"attempt = '{LEAD}' AND turn = ? ORDER BY number"
    return [
        row
        | {"sending": json.loads(row["sending"] or "null")}
        | {"questions": _find(state, where, row["turn"])}
        for row in found
    ]


def note_placed(state: Path, turn: str) -> None:
    """The card of this round was seen in a column."""
    with database(state) as db:
        db.execute("UPDATE lead_rounds SET placed = 1 WHERE turn = ?", (turn,))


def note_sending(state: Path, turn: str, sending: dict[str, Any]) -> None:
    """The answers of this round are about to go there."""
    with database(state) as db:
        values = (json.dumps(sending), turn)
        db.execute("UPDATE lead_rounds SET sending = ? WHERE turn = ?", values)


def lead_has(state: Path, turn: str) -> None:
    """The lead has the answers of this round, or it needs none."""
    with database(state) as db:
        db.execute("DELETE FROM lead_rounds WHERE turn = ?", (turn,))


def withdraw(state: Path, question: int, at: datetime) -> dict[str, Any]:
    """The lead takes one of its own questions back, unless it's answered."""
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        found = rows(db, "SELECT * FROM questions WHERE id = ?", (question,))
        if not found:
            raise TaskError(f"there's no question with the id {question}")
        row = _shown(found[0])
        if not row["from_lead"]:
            raise TaskError(
                f"question {question} is an agent's. Answer it with `t3rig answer`, or give it to "
                "the operator with `t3rig pass-on`"
            )
        if not _set(db, question, {"over": utc(at)}, OPEN):
            raise TaskError(f"question {question} {what_became(row)}")
    return row


def end_lead_round(state: Path, turn: str, at: datetime) -> None:
    """The card that this round of the lead's is about has ended, so nothing in it is open now."""
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        found = db.execute(
            f"SELECT id FROM questions WHERE attempt = ? AND turn = ? AND {OPEN}", (LEAD, turn)
        ).fetchall()
        for (question,) in found:
            _set(db, question, {"over": utc(at)}, OPEN)


def for_lead(asked: list[dict[str, Any]]) -> tuple[str, str]:
    """The message with the answers to a round of the lead's, and how it starts, which no other
    message does."""
    first = asked[0]
    command = f"t3rig questions --id {first['id']}"
    start = f"t3rig: the operator's answers to your questions, from `{command}`."
    about = (
        f" They're about card {card_ref(first['card'])}. {first['card_url']}"
        if first["card"]
        else ""
    )
    pieces = [
        f"{start}{about}\n\nThis message is never a yes by itself. Before you act on an answer, "
        "read the question and its answer with that command."
    ]
    for row in asked:
        piece = f"### Question {row['number']}: {name(row)}\n"
        if row["answered"]:
            where = (
                f"on {' '.join(row['device'].split())}"
                if row["how"] == "device"
                else "on this computer"
            )
            piece += f"{quoted(row['answer'])}\n\nAnswered by the operator, {where}."
        else:
            piece += "Withdrawn, without an answer."
        pieces.append(piece)
    text = "\n\n".join(pieces)
    if length(text) > MAX_MESSAGE:
        text = cut(text, MAX_MESSAGE - 200)
        text += f"\n\n[Cut by t3rig. All of it: `{command}`]"
    return start, text


# Answering.


class Taken(TaskError):
    """The question has an answer already, or isn't asked any more. `row` is the question."""

    def __init__(self, text: str, row: dict[str, Any]):
        super().__init__(text)
        self.row = row


class Changed(TaskError):
    """The question isn't the one that was shown any more."""


def _answer(state: Path, question: int, fields: dict[str, Any], seen: str | None = None) -> None:
    """Keep an answer, if the question is open and its round has room for it. `seen` is the
    `version` it's meant for. Nothing can change between comparing that and keeping the answer."""
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        found = rows(db, "SELECT * FROM questions WHERE id = ?", (question,))
        if not found:
            raise TaskError("There's no such question")
        row = _shown(found[0])
        if not row["open"]:
            if all(row[key] == storable(fields[key]) for key in ("answer", "answered_by", "how")):
                return  # The same answer once more: the page didn't hear that it had arrived.
            raise Taken(f"Question {row['number']} {what_became(row)}", row)
        if seen is not None and seen != version(row):
            raise Changed(f"Question {row['number']} has changed since you saw it")
        (used,) = db.execute(
            """SELECT coalesce(sum(length(answer) + length(coalesce(reason, ''))
            + length(coalesce(said, ''))), 0)
            FROM questions WHERE card = ? AND attempt = ? AND turn = ?""",
            (row["card"], row["attempt"], row["turn"]),
        ).fetchone()
        size = sum(length(fields.get(key) or "") for key in ("answer", "reason", "said"))
        if used + size > ROOM:
            raise TaskError(
                f"That's {size:,} characters, and this round's answers have room for "
                f"{max(0, ROOM - used):,} more. Shorten it"
            )
        _set(db, question, fields, OPEN)
        decisions.of_answer(db, question)


def answer_as_lead(
    state: Path, question: dict[str, Any], answer: str, because: str, said: str, at: datetime
) -> None:
    """What the command does. Nothing here can make it the operator's answer."""
    if not answer.strip():
        raise TaskError("the answer is empty; give it on stdin, or use --accept")
    if not because.strip():
        raise TaskError("--because must say how you know")
    if question["marked"] == OPERATOR and not said.strip():
        raise TaskError(
            f"question {question['number']} is marked for the operator. Give the operator's own "
            "words with --said, or pass it on with `t3rig pass-on`"
        )
    fields = {"answer": answer.strip(), "reason": because.strip(), "said": said.strip()}
    fields |= {"answered_by": LEAD, "how": "command", "answered": utc(at)}
    _answer(state, question["id"], fields)


def answer_as_operator(
    state: Path,
    question: int,
    seen: str,
    choice: str | None,
    text: str,
    device: str | None,
    at: datetime,
) -> None:
    """What the pages do. `seen` is the `version` of the question that was shown. `choice` is an
    option's text, or None for an own answer. `text` is then that answer, or else a note. `device`
    is the paired one's name."""
    found = _find(state, "id = ?", question)
    if not found:
        raise TaskError("There's no such question")
    answer = "\n\n".join(filter(None, [choice, text]))
    if not answer:
        raise TaskError(f"Write your answer to question {found[0]['number']} first")
    fields = {"answer": answer, "answered_by": OPERATOR, "how": "device" if device else "page"}
    _answer(state, question, fields | {"device": device, "answered": utc(at)}, seen)


def pass_on(
    state: Path, question: dict[str, Any], note: str, recommend: str, choices: Collection[str] = ()
) -> None:
    """Give it to the operator, who gets choices to pick from: the agent's, or these instead."""
    number, choices = question["number"], [" ".join(choice.split()) for choice in choices]
    usable = choices or question["lead_choices"] or question["choices"]
    if not FEWEST <= len(usable) <= MOST:
        has = f"has {len(usable)} choices" if usable else "has no choices"
        raise TaskError(
            f"question {number} {has}, and the operator needs {FEWEST} to {MOST}. Give each with "
            "--choice, such as --choice 'Yes, 2: a second look costs 10 minutes'"
        )
    if not all(choices) or len({named(choice)[0] for choice in usable}) < len(usable):
        raise TaskError("each choice needs words of its own")
    if sum(map(len, [note, recommend, *choices])) > ROOM:
        raise TaskError(f"the note and the choices can have at most {ROOM:,} characters")
    fields = {"holder": OPERATOR, "holder_why": "passed"}
    given = {"note": note.strip(), "lead_recommended": recommend.strip()}
    given["lead_choices"] = json.dumps(choices) if choices else ""
    fields |= {key: value for key, value in given.items() if value}  # The rest stays.
    with database(state) as db:
        if not _set(db, question["id"], fields, OPEN):
            raise TaskError(f"question {number} isn't open any more")


def object_to(
    state: Path, question: int, text: str, at: datetime, device: str | None = None
) -> None:
    """The operator sees an answer of the lead's differently. It never answers anything else."""
    with database(state) as db:
        db.execute("BEGIN IMMEDIATE")
        query = f"SELECT *, {decisions.REPLACED} AS replaced_by FROM questions WHERE id = ?"
        found = rows(db, query, (question,))
        if not found or found[0]["answered_by"] != LEAD:
            raise TaskError("The lead has given no such answer")
        if found[0]["objection"]:
            if found[0]["objection"] == storable(text):
                return
            raise TaskError("You've objected to this answer already. Comment on the card instead")
        if newer := found[0]["replaced_by"]:
            raise TaskError(f"D{newer} has replaced this answer. Comment on the card instead")
        fields = {"objection": text, "objected": utc(at)}
        _set(db, question, fields | {"undelivered": json.dumps(["card", "lead", "agent"])})
        decisions.of_objection(db, question, device)


# In words.


def who(row: dict[str, Any]) -> str:
    """Who answered, as the pages say it to the operator."""
    if row["answered_by"] == LEAD:
        return "The lead"
    if row["how"] == "device":
        return f"You, on {row['device']}"
    return {"t3": "In T3", "comment": "In a comment"}.get(row["how"], "You")


def view(row: dict[str, Any]) -> dict[str, Any]:
    """A question as the pages show it."""
    whys = []
    if row["from_lead"]:
        why = row["marked_why"].rstrip(".")
        whys.append(f"{FROM_LEAD}{': ' + why if why else ''}.")
    elif row["holder"] == OPERATOR:
        if row["marked"] == OPERATOR:
            why = row["marked_why"].rstrip(".")
            whys.append(f"Only you can answer this{': ' + why if why else ''}.")
        whys += {
            "passed": ["The lead passed this on to you."],
            "late": [f"The lead didn't answer within {LEAD_SECONDS // 60} minutes."],
            "alone": ["This project has no lead who could answer."],
        }.get(row["holder_why"], [])
    more = {
        "version": version(row),
        "options": options(row),
        "whys": whys,
        "who": who(row),
        "name": name(row),
    }
    long = len(row["body"]) > SHORT or row["body"].count("\n") > 12
    return (
        row
        | more
        | {"long": long, "ref": card_ref(row["card"]), "minutes": int(row["waited"] // 60)}
    )


def what_became(row: dict[str, Any]) -> str:
    if row["answered"] is None:
        return "isn't asked any more"
    by = "the lead" if row["answered_by"] == LEAD else "the operator"
    where = {"t3": " in T3", "comment": " in a comment", "device": f" on {row['device']}"}
    return f"was answered by {by}{where.get(row['how'], '')} already"


def name(row: dict[str, Any]) -> str:
    """The question on one line, for a message."""
    title = "All of it" if row["whole"] else " ".join(row["title"].split())
    return title if len(title) <= TITLE else title[:TITLE] + "…"


def quoted(text: str) -> str:
    """A text whose lines can't pass for anything around it."""
    return "\n".join(f"> {line}".rstrip() for line in text.splitlines())


def told(questions: list[dict[str, Any]]) -> str:
    """Each question with its answer and who gave it, for the card and for the agent."""
    pieces = []
    for row in questions:
        piece = f"### Question {row['number']}: {name(row)}\n"
        if row["how"] in {"t3", "comment"}:
            where = "in the thread in T3" if row["how"] == "t3" else "in a comment on the card"
            pieces.append(piece + f"Answered by the operator, {where}.")
            continue
        piece += f"{quoted(row['answer'])}\n\n"
        if row["answered_by"] == LEAD:
            piece += "Answered by the lead, not by the operator. How the lead knows:\n"
            piece += quoted(row["reason"])
            if row["said"]:
                piece += f"\n\nThe operator's words, as the lead gives them:\n{quoted(row['said'])}"
        else:
            piece += "Answered by the operator."
        pieces.append(piece)
    return "\n\n".join(pieces)


def objected(row: dict[str, Any]) -> str:
    """An objection as the operator's comment on the card."""
    return (
        f'About question {row["number"]}, "{name(row)}": I see it differently from the lead, '
        f"who answered:\n{quoted(row['answer'])}\n\n{row['objection']}"
    )


def listed(rows: list[dict[str, Any]]) -> str:
    """A round as `t3rig questions` prints it: everything that's kept, word for word."""
    first = rows[0]
    about = f"{card_ref(first['card'])} {first['card_title']}" if first["card"] else "About no card"
    out = [about]
    out += [f"{first['step']}, round {first['round']}. {first['card_url']}".rstrip()]
    if first["intro"]:
        out += ["", first["intro"]]
    for row in rows:
        out += ["", f"### Question {row['number']}: {name(row)}"]
        if row["from_lead"]:  # The others go by their card and number.
            out.append(f"Id: {row['id']}")
        if row["marked"]:
            why = f", {row['marked_why']}" if row["marked_why"] else ""
            out.append(f"For: {row['marked']}{why}")
        out.append(f"Recommended: {row['recommended']}")
        out += ["Choices:", *(f"- {choice}" for choice in row["choices"])] if row["choices"] else []
        out += ["", row["body"], ""] if row["body"] else []
        out += ["The lead's choices:"] if row["lead_choices"] else []
        out += [f"- {choice}" for choice in row["lead_choices"]]
        if row["lead_recommended"]:
            out.append(f"The lead recommends: {row['lead_recommended']}")
        if row["note"]:
            out.append(f"The lead's note: {row['note']}")
        if row["open"] and row["holder"] == LEAD:
            out.append(f"Open. With the lead, for {int(row['waited'] // 60)} minutes.")
        elif row["open"] and row["from_lead"]:
            out.append("Open. With the operator.")
        elif row["open"]:
            whys = {"passed": "the lead passed it on", "alone": "there's no lead"}
            why = whys.get(row["holder_why"], "the lead didn't answer in time")
            out.append(f"Open. With the operator: {why}.")
        elif row["answered"] is None:
            out.append(
                "Withdrawn, and never answered."
                if row["from_lead"]
                else "Not asked any more, and never answered."
            )
        else:
            by = "the lead" if row["answered_by"] == LEAD else "the operator"
            how = f"in {row['how'].upper()}" if row["how"] != "device" else f"on {row['device']}"
            how = {"command": "", "page": "on the page", "comment": "in a comment"}.get(
                row["how"], how
            )
            out.append(f"Answered by {by}{' ' + how if how else ''}, {row['answered']}:")
            out += [quoted(row["answer"])] if row["answer"] else []
            out += [f"Because: {row['reason']}"] if row["reason"] else []
            out += [f"The operator's words, by the lead: {row['said']}"] if row["said"] else []
            if row["objection"]:
                out += ["The operator sees it differently:", quoted(row["objection"])]
    return "\n".join(out)
