"""The database of finished steps and papers, and the files it takes them over from."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from t3rig.cli import main
from t3rig.paper import editions, read_edition, save_edition
from t3rig.project import load_project
from t3rig.scheduler import state_file
from t3rig.state import STEP, History, database, import_files
from t3rig.threads import TaskError


@pytest.fixture
def state(tmp_path):
    return tmp_path / "tasks-key.json"


def step(thread="t", **changes):
    record = dict.fromkeys(STEP, "x") | {"round": 1, "thread": thread}
    return record | {"started": None, "ended": "2026-12-28T10:00:00+00:00"} | changes


def paper(to="2026-12-28T10:00+01:00", headline="Old"):
    return {"to": to, "words": {"stories": [{"headline": headline}]}, "records": {}}


def old_steps(state, *records, end="\n"):
    """Write these as a version before the database did."""
    with open(state.with_suffix(".history.jsonl"), "a") as handle:
        handle.write("\n".join(map(json.dumps, records)) + end)


def old_paper(state, day, edition):
    folder = state.with_suffix(".papers")
    folder.mkdir(exist_ok=True)
    (folder / f"{day}.json").write_text(json.dumps(edition))


def old_files(state):
    files = [state.with_suffix(".history.jsonl"), *state.with_suffix(".papers").iterdir()]
    return {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in files}


def test_importing_twice_adds_nothing(state):
    alone = step(None, text="no thread")
    records = [step("a", text="first"), alone, step("b"), alone, step("a", text="later")]
    old_steps(state, *records)
    old_steps(state, step("half"), end="")
    with open(state.with_suffix(".history.jsonl"), "r+") as handle:
        handle.truncate(os.path.getsize(handle.name) - 9)  # A crash while it was written.
    old_paper(state, "2026-12-28", paper())
    for _ in range(2):
        import_files(state)
        assert History(state).read() == [records[4], alone, step("b"), alone]
        assert editions(state) == ["2026-12-28"]
        assert read_edition(state, "2026-12-28") == paper()


def test_each_round_in_a_thread_is_a_step(state):
    rounds = [step(started="1"), step(started="2", round=2)]
    old_steps(state, *rounds)
    import_files(state)
    assert History(state).read() == rounds
    rounds.append(step(started="3", round=3))
    History(state).add(rounds[-1])
    assert History(state).read() == rounds


def test_a_step_recorded_twice_counts_once(state):
    history = History(state)
    for record in (step(text="first"), step("other"), step(text="later")):
        history.add(record)
    assert history.read() == [step(text="later"), step("other")]
    history.add(step(None))
    history.add(step(None))
    assert len(history.read()) == 4


def test_the_next_start_picks_up_what_an_older_version_wrote(state, monkeypatch):
    """Through both commands that import. Neither gets further than that: there's no T3 here."""
    project = load_project(Path("tasks.yaml"))
    monkeypatch.setenv("XDG_STATE_HOME", str(state.parent))
    state = state_file(project)
    state.parent.mkdir()

    def fail(*_args, **_kwargs):
        raise TaskError("far enough")

    monkeypatch.setattr("t3rig.cli.Scheduler", fail)
    old_steps(state, step("a"))
    for day in ("2026-12-26", "2026-12-27", "2026-12-28"):
        old_paper(state, day, paper())
    assert main(["run", "--once"]) == 1
    History(state).add(step("b"))
    History(state).add(step("c", text="kept"))
    save_edition(state, "2026-12-26", paper("2026-12-28T12:00+01:00", "Newer here"))

    for command, thread, to in (
        (["run", "--once"], "d", "2026-12-28T10:30+01:00"),
        (["paper"], "e", "2026-12-28T10:00+00:00"),  # Later than 10:30+01:00.
    ):
        old_steps(state, step("c", text="other"), step(thread))
        old_paper(state, "2026-12-28", paper(to, thread))
        before = old_files(state)
        assert main(command) == 1
        assert old_files(state) == before
        assert read_edition(state, "2026-12-28") == paper(to, thread)
    assert [r["thread"] for r in History(state).read()] == ["a", "b", "c", "d", "e"]
    assert History(state).read(["x"])[2]["text"] == "kept"
    assert read_edition(state, "2026-12-26") == paper("2026-12-28T12:00+01:00", "Newer here")
    assert read_edition(state, "2026-12-27") == paper()


def test_a_damaged_paper_holds_nothing_up(state):
    old_paper(state, "2026-12-27", {"no": "time"})
    old_paper(state, "2026-12-28", paper())
    (state.with_suffix(".papers") / "2026-12-26.json").write_text('{"half')
    import_files(state)
    assert editions(state) == ["2026-12-28"]


def test_two_processes_write_at_once(state):
    old_steps(state, step("old"))
    script = """
import sys
from pathlib import Path
from t3rig.paper import save_edition
from t3rig.state import History, import_files
state, me = Path(sys.argv[1]), sys.argv[2]
print("ready", flush=True)
sys.stdin.readline()
import_files(state)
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
    assert len(history.read()) == 201 and len(editions(state)) == 200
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
