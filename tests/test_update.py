"""The helper that updates t3rig itself keeps a new version only if it polls."""

import subprocess
from datetime import UTC, datetime, timedelta

from t3rig import update
from t3rig.store.state import load_state, save_state
from t3rig.update import decide, polled, result_file, status


class Stand:
    """Stand-ins for the restart, the poll, bringing back a version and the lead."""

    def __init__(self, polls_after: float | None):
        self.moment = datetime(2026, 12, 27, 9, tzinfo=UTC)
        self.polls_after = polls_after  # Seconds after a restart, or never.
        self.done: list[str] = []
        self.restarted = None

    def clock(self):
        return self.moment

    def sleep(self, seconds):
        self.moment += timedelta(seconds=seconds)

    def restart(self):
        self.done.append("restart")
        self.restarted = self.moment

    def polled_since(self, moment):
        if self.polls_after is None or self.done.count("restart") > 1:
            return False
        return self.moment >= self.restarted + timedelta(seconds=self.polls_after)

    def decide(self):
        return decide(
            self.restart,
            lambda: self.done.append("stop"),
            self.polled_since,
            lambda: self.done.append("restore"),
            lambda text: self.done.append(f"tell: {text}"),
            self.clock,
            self.sleep,
        )


def test_a_new_version_that_polls_is_kept():
    stand = Stand(polls_after=20)
    assert stand.decide() == "kept"
    assert stand.done == ["restart"]


def test_a_new_version_that_doesnt_poll_within_a_minute_is_brought_back():
    stand = Stand(polls_after=None)
    assert stand.decide() == "restored"
    assert stand.done[:4] == ["restart", "stop", "restore", "restart"]
    assert stand.done[4].startswith("tell: t3rig: its new version didn't poll")


def test_a_restart_that_fails_brings_the_previous_version_back():
    stand = Stand(polls_after=None)
    works = stand.restart

    def restart():
        if "restore" not in stand.done:
            raise subprocess.CalledProcessError(1, "systemctl")
        works()

    stand.restart = restart
    assert stand.decide() == "restored"
    assert stand.done[:3] == ["stop", "restore", "restart"]
    assert stand.done[3].startswith("tell: t3rig: its new version couldn't be started")


def test_the_lead_hears_when_the_previous_version_doesnt_come_back_either():
    stand = Stand(polls_after=None)

    def restart():
        raise subprocess.CalledProcessError(1, "systemctl")

    stand.restart = restart
    assert stand.decide() == "failed"
    assert "t3rig may not be running" in stand.done[-1]


def test_only_a_poll_after_the_restart_counts(tmp_path):
    state = tmp_path / "runs.json"
    restart = datetime(2026, 12, 27, 9, tzinfo=UTC)
    save_state(
        state.with_suffix(".poll.json"), {"at": (restart - timedelta(seconds=1)).isoformat()}
    )
    assert not polled(state)(restart)
    save_state(
        state.with_suffix(".poll.json"), {"at": (restart + timedelta(seconds=1)).isoformat()}
    )
    assert polled(state)(restart)


def test_the_check_says_what_the_helper_decided(tmp_path):
    state = tmp_path / "runs.json"
    assert not status(state, "1", "abc", sleep=lambda _: None)  # Nothing decided in time.
    save_state(result_file(state), {"card": "1", "after": "abc", "result": "kept"})
    assert status(state, "1", "abc", sleep=lambda _: None)
    assert not status(state, "1", "def", sleep=lambda _: None)  # Another version's.
    save_state(result_file(state), {"card": "1", "after": "abc", "result": "restored"})
    assert not status(state, "1", "abc", sleep=lambda _: None)


def test_a_much_older_t3rig_isnt_updated_by_itself(tmp_path, monkeypatch, capsys):
    """What it kept isn't read any more. Nothing has changed or restarted then."""
    state = tmp_path / "tasks.json"
    save_state(result_file(state), {"card": "1"})
    for name, value in {"CARD": "2", "BEFORE": "a", "AFTER": "b", "STATE": str(state)}.items():
        monkeypatch.setenv(f"T3RIG_{name}", value)
    monkeypatch.delenv("T3RIG_TASKS", raising=False)
    monkeypatch.setattr("t3rig.update.subprocess.run", None)
    assert update.main(["start", "--service", "x"]) == 1
    assert "commit 7a21c62 first, or restart x by hand" in capsys.readouterr().err
    assert load_state(result_file(state)) == {"card": "1"} and len(list(tmp_path.iterdir())) == 1


def test_each_poll_says_when_it_worked(tmp_path):
    from dataclasses import replace

    from t3rig.config.project import load_project
    from t3rig.work.scheduler import Scheduler
    from tests.helpers.memory_t3 import MemoryT3
    from tests.work.test_scheduler import EXAMPLE, FakeBoard

    project = replace(load_project(EXAMPLE), cwd=tmp_path, parallel=1, worktrees=False)
    runner = Scheduler(project, FakeBoard(), MemoryT3(provider="codex"), tmp_path / "runs.json")
    runner.clock = lambda: datetime(2026, 12, 27, 9, 30, tzinfo=UTC)
    runner.tick()
    assert polled(runner.path)(datetime(2026, 12, 27, 9, 29, tzinfo=UTC))
