"""The database of finished steps and papers."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from t3rig.pages.paper import editions, read_edition
from t3rig.store.state import SCHEMA, STEP, History, database
from t3rig.t3.threads import TaskError


@pytest.fixture
def state(tmp_path):
    return tmp_path / "tasks-key.json"


def step(thread="t", **changes):
    record = dict.fromkeys(STEP, "x") | {"round": 1, "thread": thread}
    return record | {"started": None, "ended": "2026-12-28T10:00:00+00:00"} | changes


def test_each_round_in_a_thread_is_a_step(state):
    rounds = [step(started=str(n), round=n) for n in (1, 2, 3)]
    for record in rounds:
        History(state).add(record)
    assert History(state).read() == rounds


def test_a_step_recorded_twice_counts_once(state):
    history = History(state)
    for record in (step(text="first"), step("other"), step(text="later")):
        history.add(record)
    assert history.read() == [step(text="later"), step("other")]
    history.add(step(None))
    history.add(step(None))
    assert len(history.read()) == 4


def test_a_database_with_an_older_schema_gets_the_tables_it_lacks(state, tmp_path):
    with closing(sqlite3.connect(state.with_suffix(".db"))) as db, db:
        db.execute(SCHEMA[0])
        db.execute("INSERT INTO steps (card) VALUES ('1')")
        db.execute("PRAGMA user_version = 1")  # As a t3rig with other tables left it.
    tables = "SELECT name FROM sqlite_master ORDER BY name"
    with database(state) as db, database(tmp_path / "new.json") as new:
        assert db.execute(tables).fetchall() == new.execute(tables).fetchall()
        assert db.execute("SELECT card FROM steps").fetchall() == [("1",)]


def test_two_processes_write_at_once(state):
    script = """
import sys
from pathlib import Path
from t3rig.pages.paper import save_edition
from t3rig.store.state import History
state, me = Path(sys.argv[1]), sys.argv[2]
print("ready", flush=True)
sys.stdin.readline()
for n in range(100):
    History(state).add({"card": me, "thread": f"{me}-{n}", "ended": "2026-12-28T10:00:00+00:00"})
    save_edition(state, f"{me}-{n}", {"n": n})
"""
    pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    both = [
        subprocess.Popen([sys.executable, "-c", script, state, me], text=True, **pipes)
        for me in ("one", "two")
    ]
    for process in both:
        assert process.stdout.readline() == "ready\n"
    for process in both:  # Together, with no database yet.
        process.stdin.write("go\n")
        process.stdin.flush()
    for process in both:
        _, errors = process.communicate(timeout=60)
        assert (process.returncode, errors) == (0, "")
    history = History(state)
    assert len(history.read()) == 200 and len(editions(state)) == 200
    for me in ("one", "two"):
        assert [r["thread"] for r in history.read([me])] == [f"{me}-{n}" for n in range(100)]
        assert all(read_edition(state, f"{me}-{n}") == {"n": n} for n in range(100))


def test_only_the_steps_asked_for_are_read(state):
    history = History(state)
    start = datetime(2026, 12, 28, 10, tzinfo=UTC)
    for card, minutes in (("1", -1), ("1", 0), ("2", 1)):
        history.add(step(None, card=card, ended=(start + timedelta(minutes=minutes)).isoformat()))
    assert [r["card"] for r in history.read(["1", "3"])] == ["1", "1"] and not history.read([])
    elsewhere = start.astimezone(datetime.strptime("+0530", "%z").tzinfo)
    assert [r["card"] for r in history.read(since=elsewhere)] == ["1", "2"]
    with database(state) as db:
        for wanted, index in (
            ("card IN (SELECT value FROM json_each('[]'))", "steps_by_card"),
            ("julianday(ended) >= julianday('2026-12-28')", "steps_by_end"),
        ):
            plan = db.execute(f"EXPLAIN QUERY PLAN SELECT * FROM steps WHERE {wanted}").fetchall()
            assert index in str(plan)


def test_the_database_is_the_owners(state):
    History(state).add(step(text="half an emoji: \ud83d"))
    assert History(state).read()[0]["text"] == "half an emoji: ?"
    assert state.with_suffix(".db").stat().st_mode & 0o777 == 0o600


def test_a_damaged_database_is_an_ordinary_error(state):
    state.with_suffix(".db").write_text("not a database, but long enough to be read as one" * 20)
    with pytest.raises(TaskError, match="can't use the database"):
        History(state).read()
