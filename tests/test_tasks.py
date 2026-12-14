from dataclasses import replace
from pathlib import Path

import pytest

from t3rig.boards import ADAPTERS, Card
from t3rig.cli import main
from t3rig.task_spec import load_project
from t3rig.tasks import Scheduler, state_file
from t3rig.threads import MemoryT3, RigError
from t3rig.tracker import TrackerError

EXAMPLE = Path("examples/tasks/project.yaml")


class FakeBoard:
    def __init__(self):
        self.rows = {1: Card(1, "Title", "Requirements", "url", frozenset(), "ready")}
        self.notes = {1: ["user comment"]}
        self.fail = False

    def cards(self):
        return list(self.rows.values())

    def comments(self, number):
        return self.notes.get(number, [])

    def comment(self, number, body):
        self.notes.setdefault(number, []).append(body)

    def move(self, card, state):
        if self.fail:
            raise TrackerError("offline")
        self.rows[card.number] = replace(card, state=state)


@pytest.fixture
def runner(tmp_path):
    project = replace(load_project(EXAMPLE), cwd=tmp_path, parallel=1, worktrees=False)
    return Scheduler(project, FakeBoard(), MemoryT3(provider="codex"), tmp_path / "runs.json")


def reply(runner, text, status="completed"):
    t3 = runner.t3
    tid = t3.sent[-1][0]
    t3.say(tid, text)
    t3.put("test", threadId=tid, status=status)
    runner.tick()


def test_feature_restart_review_and_fix(runner):
    board, t3 = runner.board, runner.t3
    runner.tick()
    assert board.rows[1].state == "running"
    assert len(t3.sent) == 1
    assert all(x in t3.sent[0][1] for x in ["Requirements", "user comment", "acceptance criteria"])
    t3.threads[0]["status"] = "running"
    runner = Scheduler(runner.project, board, t3, runner.path)
    runner.tick()
    assert len(t3.sent) == 1
    reply(runner, "patched\nT3RIG DONE")
    assert board.rows[1].state == "review"
    runner.tick()
    assert "patched" in t3.sent[-1][1]
    reply(runner, "Missing check\nT3RIG CHANGES")
    runner.tick()
    assert "Missing check" in t3.sent[-1][1]
    reply(runner, "fixed\nT3RIG DONE")
    runner.tick()
    reply(runner, "approved\nT3RIG DONE")
    assert board.rows[1].state == "done"
    assert len({x[0] for x in t3.sent}) == len(t3.archived) == 4
    assert not runner.runs and not t3.threads


def test_review_cap(runner):
    for _ in range(2):
        runner.tick()
        reply(runner, "T3RIG DONE")
        runner.tick()
        reply(runner, "T3RIG CHANGES")
    assert runner.board.rows[1].state == "blocked"
    assert "limit" in runner.board.notes[1][-1]


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("Ready", "completed"),
        ("T3RIG DONE", "failed"),
        ("T3RIG BLOCKED", "completed"),
        ("T3RIG DONE.", "completed"),
    ],
)
def test_no_implicit_success(runner, text, status):
    runner.tick()
    reply(runner, text, status)
    assert runner.board.rows[1].state == "blocked"


def test_coordinator_releases_slot_and_resumes(runner):
    rows = runner.board.rows
    rows[1] = replace(rows[1], labels=frozenset({"workflow::project"}))
    rows[2] = replace(rows[1], number=2, labels=frozenset({"task::research"}))
    runner.tick()
    assert rows[2].state == "ready"
    reply(runner, "T3RIG WAIT #2")
    assert rows[2].state == "running"
    reply(runner, "evidence\nT3RIG DONE")
    runner.tick()
    assert "Child #2 reached Done" in runner.t3.sent[-1][1]
    reply(runner, "T3RIG DONE")
    assert rows[1].state == rows[2].state == "done"


def test_withdraw_running_card(runner):
    runner.tick()
    runner.t3.threads[0]["status"] = "running"
    runner.board.rows.clear()
    runner.tick()
    assert not runner.runs and not runner.t3.threads
    assert runner.t3.archived[0]["status"] == "interrupted"


def test_resume_pending_transition(runner):
    runner.tick()
    runner.board.fail = True
    with pytest.raises(TrackerError):
        reply(runner, "T3RIG DONE")
    runner.board.fail = False
    restarted = Scheduler(runner.project, runner.board, runner.t3, runner.path)
    restarted.tick()
    assert runner.board.rows[1].state == "review"
    assert len(runner.t3.sent) == 1 and len(runner.board.notes[1]) == 2


def test_invalid_selection_is_blocked(runner):
    rows = runner.board.rows
    rows[1] = replace(rows[1], labels=frozenset({"task::review", "workflow::feature"}))
    runner.tick()
    assert rows[1].state == "blocked" and not runner.t3.sent


def test_worktree_reuse(runner, monkeypatch, tmp_path):
    runner.project = replace(runner.project, worktrees=True)
    runner.t3.project_root = str(tmp_path)
    folder = tmp_path / ".t3-worktrees/issue-1"
    monkeypatch.setattr("t3rig.tasks.find_worktree", lambda *_: folder if folder.exists() else None)
    monkeypatch.setattr(
        "t3rig.tasks.new_worktree", lambda *_: {"type": "worktree", "branch": "issue-1"}
    )
    runner.tick()
    reply(runner, "T3RIG DONE")
    runner.tick()
    assert runner.t3.threads[0]["worktreePath"] == str(folder)
    assert runner.t3.actions[-1][1]["workspaceStrategy"]["type"] == "existing_worktree"


def test_config_and_isolation(tmp_path):
    assert main(["tasks", str(EXAMPLE), "--check"]) == 0
    assert main(["tasks", "rigs/self/tasks.yaml", "--check"]) == 0
    project = load_project(EXAMPLE)
    gh = replace(project, tracker=replace(project.tracker, kind="github"))
    assert state_file(gh) != state_file(project)
    for old, new in [
        ("gitlab", "missing"),
        ("steps: [coordinate]", "steps: [oops]"),
        ("max_parallel: 2", "worktrees: false\nmax_parallel: 2"),
        ("review: In review", "review: Ready"),
    ]:
        path = tmp_path / "project.yaml"
        path.write_text(EXAMPLE.read_text().replace(old, new))
        with pytest.raises(RigError):
            load_project(path)


def test_preview_uses_registered_provider_without_writes(monkeypatch, capsys):
    board = FakeBoard()
    monkeypatch.setitem(ADAPTERS, "gitlab", lambda config: board)
    assert main(["tasks", str(EXAMPLE), "--preview"]) == 0
    assert "implement → review" in capsys.readouterr().out
    assert board.rows[1].state == "ready" and board.notes[1] == ["user comment"]


def test_disappeared_thread_does_not_repeat_work(runner):
    runner.tick()
    runner.t3.threads.clear()
    runner.tick()
    assert runner.board.rows[1].state == "blocked"
    assert len(runner.t3.sent) == 1


def test_cycle_is_blocked(runner):
    rows = runner.board.rows
    rows[1] = replace(rows[1], labels=frozenset({"task::coordinate"}))
    rows[2] = replace(rows[1], number=2)
    runner.tick()
    reply(runner, "T3RIG WAIT #2")
    reply(runner, "T3RIG WAIT #1")
    assert rows[2].state == "blocked"
    assert "cycle" in runner.board.notes[2][-1]
