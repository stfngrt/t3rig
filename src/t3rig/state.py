"""What t3rig keeps on this machine: running work in a JSON file, finished steps, papers, cards and
merge requests in a database, and a lock."""

import fcntl
import json
import os
import sqlite3
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any

from t3rig.threads import TaskError


def state_folder() -> Path:
    root = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    return Path(root) / "t3rig"


def load_state(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise TaskError(f"can't read state {path}: {error}") from error


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
        json.dump(state, handle, indent=2)
    os.replace(handle.name, path)


# What the history keeps of a step: see `Scheduler.record`.
STEP = (
    *("card", "title", "url", "attempt", "workflow", "task", "round"),
    *("started", "ended", "result", "text", "thread", "link"),
)
# `identity` is the same for two records of one step: see `identify`.
SCHEMA = (
    f"""CREATE TABLE IF NOT EXISTS steps (id INTEGER PRIMARY KEY, identity TEXT UNIQUE,
    {", ".join(f"{name} {'INTEGER' if name == 'round' else 'TEXT'}" for name in STEP)})""",
    "CREATE INDEX IF NOT EXISTS steps_by_card ON steps (card)",
    "CREATE INDEX IF NOT EXISTS steps_by_end ON steps (julianday(ended))",
    "CREATE TABLE IF NOT EXISTS papers (day TEXT PRIMARY KEY, paper TEXT NOT NULL)",
    # See devices.py. The times are in seconds. An id is never used again, so an open page of a
    # removed device can't pass for a new one.
    """CREATE TABLE IF NOT EXISTS pairing
    (id INTEGER PRIMARY KEY, hash TEXT, ends REAL, wrong INTEGER)""",
    """CREATE TABLE IF NOT EXISTS devices
    (id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT, name TEXT, paired REAL, used REAL)""",
    # See finished.py. An older t3rig may run with this file again, so tables are only ever added.
    # The open cards as the last poll saw them.
    """CREATE TABLE IF NOT EXISTS open_cards
    (card TEXT PRIMARY KEY, state TEXT, title TEXT, url TEXT, body TEXT, labels TEXT,
    missed INTEGER NOT NULL)""",
    # `body` and `comments` are NULL until they're known. `again` is when to ask for what's missing,
    # or NULL if there's nothing left to ask for, and `problem` is why it's missing.
    """CREATE TABLE IF NOT EXISTS finished_cards (card TEXT PRIMARY KEY, title TEXT, url TEXT,
    body TEXT, labels TEXT, comments TEXT, workflow TEXT, how TEXT, ended TEXT, request TEXT,
    filled INTEGER, copied TEXT, again TEXT, tries INTEGER, problem TEXT, changed REAL)""",
    "CREATE INDEX IF NOT EXISTS finished_by_end ON finished_cards (ended)",
    # `live`: its card went live with it. `wanted`: how it ended isn't known yet.
    """CREATE TABLE IF NOT EXISTS merge_requests (url TEXT PRIMARY KEY, iid TEXT, title TEXT,
    card TEXT, branch TEXT, state TEXT, opened TEXT, ended TEXT, live INTEGER, wanted INTEGER,
    changed REAL)""",
    "CREATE INDEX IF NOT EXISTS merge_requests_by_card ON merge_requests (card)",
    # What was so when a step ran and a changed tasks.yaml no longer tells: see `Scheduler.facts`.
    "CREATE TABLE IF NOT EXISTS step_facts (step INTEGER PRIMARY KEY, facts TEXT NOT NULL)",
    # How far the merge requests from before were read, by code host.
    "CREATE TABLE IF NOT EXISTS filling (host TEXT PRIMARY KEY, progress TEXT)",
    # See questions.py. A round is the `turn` of a thread that asked it. `holder` is who the
    # question is with, "lead" or "operator", and `waited` the seconds it has counted with the lead.
    # `over` is when it stopped being asked without an answer. `undelivered` is where an objection
    # still has to go. `changed` leaves out `waited`. The lead's own questions
    # have the attempt "lead", and no card if they aren't about one.
    """CREATE TABLE IF NOT EXISTS questions (id INTEGER PRIMARY KEY AUTOINCREMENT,
    card TEXT, card_title TEXT, card_url TEXT, attempt TEXT, step TEXT, round INTEGER, thread TEXT,
    link TEXT, turn TEXT, number INTEGER, intro TEXT, title TEXT, body TEXT, whole INTEGER,
    marked TEXT, marked_why TEXT, recommended TEXT, choices TEXT, asked TEXT,
    holder TEXT, holder_why TEXT, waited REAL, note TEXT, lead_recommended TEXT,
    lead_choices TEXT,
    answer TEXT, answered_by TEXT, how TEXT, device TEXT, reason TEXT, said TEXT, answered TEXT,
    over TEXT, objection TEXT, objected TEXT, undelivered TEXT, changed REAL,
    UNIQUE (card, attempt, turn, number))""",
    "CREATE INDEX IF NOT EXISTS questions_by_answer ON questions (answered)",
    # The lead's own rounds whose answers it hasn't got yet. `placed` is whether the card was ever
    # seen in a column, and `sending` where the message was about to go.
    "CREATE TABLE IF NOT EXISTS lead_rounds (turn TEXT PRIMARY KEY, placed INTEGER, sending TEXT)",
)
INSERT_STEP = f"""INSERT INTO steps (identity, {", ".join(STEP)})
    VALUES (?{", ?" * len(STEP)}) ON CONFLICT (identity) DO """
REPLACE_STEP = f"UPDATE SET {', '.join(f'{name} = excluded.{name}' for name in STEP)}"
SAVE_PAPER = "INSERT OR REPLACE INTO papers (day, paper) VALUES (?, ?)"


@contextmanager
def database(state: Path) -> Iterator[sqlite3.Connection]:
    """The project's database, beside its state file. Each use has its own connection, so any thread
    or process can read and write. What's written is kept only if the block ends without error."""
    path = state.with_suffix(".db")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600)  # SQLite would let others read it.
    try:
        connection = sqlite3.connect(path, timeout=30, isolation_level="IMMEDIATE")
        with closing(connection) as db, db:
            for statement in SCHEMA:
                db.execute(statement)
            yield db
    except sqlite3.Error as error:
        raise TaskError(f"can't use the database {path}: {error}") from error


def identify(record: dict[str, Any]) -> str | None:
    """What tells a step from others: a crash before the state is saved records the same one again.
    A thread that its card came back to has a step for each time. None without a thread, as nothing
    tells those steps apart."""
    if not record.get("thread"):
        return None
    return json.dumps([record.get(key) for key in ("thread", "started", "attempt", "round")])


def storable(value: Any) -> Any:
    """A text can hold half an emoji, which SQLite can't store."""
    return value.encode(errors="replace").decode() if isinstance(value, str) else value


def row(identity: str | None, record: dict[str, Any]) -> list[Any]:
    return [identity] + [storable(record.get(name)) for name in STEP]


class History:
    """The finished steps, in the order they were recorded."""

    def __init__(self, state: Path):
        self.state = state

    def add(self, record: dict[str, Any]) -> None:
        with database(self.state) as db:
            query = f"{INSERT_STEP}{REPLACE_STEP} RETURNING id"
            step = db.execute(query, row(identify(record), record)).fetchone()[0]
            if facts := record.get("facts"):
                db.execute(
                    "INSERT OR REPLACE INTO step_facts VALUES (?, ?)", [step, json.dumps(facts)]
                )

    def read(
        self, cards: Iterable[str] | None = None, since: datetime | None = None
    ) -> list[dict[str, Any]]:
        """Every step, or only those of these cards, or those that ended since then. One from a
        t3rig that kept its `facts` has those too."""
        wanted, values = ["1"], []
        if cards is not None:
            wanted.append("card IN (SELECT value FROM json_each(?))")
            values.append(json.dumps(list(cards)))
        if since is not None:
            wanted.append("julianday(ended) >= julianday(?)")
            values.append(since.isoformat())
        query = (
            f"SELECT facts, {', '.join(STEP)} FROM steps LEFT JOIN step_facts ON step = id "
            f"WHERE {' AND '.join(wanted)} ORDER BY id"
        )
        with database(self.state) as db:
            return [
                dict(zip(STEP, found, strict=True))
                | ({"facts": json.loads(facts)} if facts else {})
                for facts, *found in db.execute(query, values)
            ]


def import_files(state: Path) -> None:
    """Add what the database is missing from the files that t3rig used before it, and that an older
    version still writes when an update fails. The files are never changed."""
    steps: dict[str, dict[str, Any]] = {}
    seen: Counter[str] = Counter()
    history = state.with_suffix(".history.jsonl")
    for line in history.read_bytes().splitlines() if history.exists() else []:
        try:
            record = json.loads(line)
        except ValueError:
            continue  # A crash mid-write leaves a partial line.
        identity = identify(record)
        if identity is None:  # Equal lines are steps of their own, so they're counted.
            text = json.dumps(record)
            seen[text] += 1
            identity = json.dumps([text, seen[text]])
        steps[identity] = record
    papers: dict[str, dict[str, Any]] = {}
    for path in state.with_suffix(".papers").glob("????-??-??.json"):
        with suppress(
            ValueError, KeyError, TypeError
        ):  # A damaged one keeps nothing from starting.
            paper = json.loads(path.read_text())
            written(paper)
            papers[path.stem] = paper
    with database(state) as db:
        db.execute(
            "BEGIN IMMEDIATE"
        )  # So no newer paper is written between the look and the write.
        db.executemany(INSERT_STEP + "NOTHING", [row(i, record) for i, record in steps.items()])
        kept = {
            day: json.loads(paper) for day, paper in db.execute("SELECT day, paper FROM papers")
        }
        for day, paper in papers.items():
            if day not in kept or written(paper) > written(kept[day]):
                db.execute(SAVE_PAPER, (day, json.dumps(paper)))


def written(paper: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(paper["to"])


@contextmanager
def single_runner(path: Path) -> Iterator[None]:
    """Hold the project's lock, so one `t3rig run` works on it at a time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Opened without truncating, so a refused process can't wipe the holder's record.
    with open(path.with_suffix(".lock"), "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            lock.seek(0)
            raise TaskError(
                f"t3rig is already running for this project ({lock.read() or 'unknown process'})"
            ) from error
        lock.seek(0)
        lock.truncate()
        lock.write(f"pid {os.getpid()}")
        lock.flush()
        yield


def running(path: Path) -> int | None:
    """The process that holds the project's lock, if one does."""
    try:
        with open(path.with_suffix(".lock")) as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                found = lock.read().removeprefix("pid ")
                return int(found) if found.isdigit() else None
    except FileNotFoundError:
        pass
    return None
