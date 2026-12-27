from dataclasses import replace
from pathlib import Path

import pytest

from t3rig.boards import ADAPTERS, Card, TrackerError
from t3rig.cli import main
from t3rig.project import load_project
from t3rig.scheduler import Scheduler, state_file
from t3rig.threads import MemoryT3, TaskError

EXAMPLE = Path("examples/tasks.yaml")


class FakeBoard:
    def __init__(self):
        self.rows = {"1": Card("1", "Title", "Requirements", "url", frozenset(), "ready")}
        self.notes = {"1": ["user comment"]}
        self.fail = False

    def cards(self):
        return list(self.rows.values())

    def comments(self, card_id):
        return self.notes.get(card_id, [])

    def comment(self, card_id, body):
        self.notes.setdefault(card_id, []).append(body)

    def move(self, card, state):
        if self.fail:
            raise TrackerError("offline")
        self.rows[card.id] = replace(card, state=state)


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
    assert board.rows["1"].state == "running"
    assert len(t3.sent) == 1
    assert all(x in t3.sent[0][1] for x in ["Requirements", "user comment", "acceptance criteria"])
    t3.threads[0]["status"] = "running"
    runner = Scheduler(runner.project, board, t3, runner.path)
    runner.tick()
    assert len(t3.sent) == 1
    reply(runner, "patched\nT3RIG DONE")
    assert board.rows["1"].state == "review"
    runner.tick()
    assert "patched" in t3.sent[-1][1]
    reply(runner, "Missing check\nT3RIG CHANGES")
    runner.tick()
    assert "Missing check" in t3.sent[-1][1]
    reply(runner, "fixed\nT3RIG DONE")
    runner.tick()
    reply(runner, "approved\nT3RIG DONE")
    assert board.rows["1"].state == "done"
    assert len({x[0] for x in t3.sent}) == len(t3.archived) == 4
    assert not runner.runs and not t3.threads


def test_review_cap(runner):
    for _ in range(2):
        runner.tick()
        reply(runner, "T3RIG DONE")
        runner.tick()
        reply(runner, "T3RIG CHANGES")
    assert runner.board.rows["1"].state == "blocked"
    assert "limit" in runner.board.notes["1"][-1]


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
    assert runner.board.rows["1"].state == "blocked"


def test_coordinator_releases_slot_and_resumes(runner):
    rows = runner.board.rows
    rows["1"] = replace(rows["1"], labels=frozenset({"workflow::project"}))
    rows["2"] = replace(rows["1"], id="2", labels=frozenset({"task::research"}))
    runner.tick()
    assert rows["2"].state == "ready"
    reply(runner, "T3RIG WAIT #2")
    assert rows["2"].state == "running"
    reply(runner, "evidence\nT3RIG DONE")
    runner.tick()
    assert "Child #2 reached Done" in runner.t3.sent[-1][1]
    reply(runner, "T3RIG DONE")
    assert rows["1"].state == rows["2"].state == "done"


def test_withdraw_running_card(runner):
    runner.tick()
    runner.t3.threads[0]["status"] = "running"
    runner.board.rows.clear()
    runner.tick()
    assert runner.runs and runner.t3.threads  # One incomplete listing stops nothing.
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
    assert runner.board.rows["1"].state == "review"
    assert len(runner.t3.sent) == 1 and len(runner.board.notes["1"]) == 2


def test_invalid_selection_is_blocked(runner):
    rows = runner.board.rows
    rows["1"] = replace(rows["1"], labels=frozenset({"task::review", "workflow::feature"}))
    runner.tick()
    assert rows["1"].state == "blocked" and not runner.t3.sent


def test_worktree_reuse(runner, monkeypatch, tmp_path):
    runner.project = replace(runner.project, worktrees=True)
    runner.t3.project_root = str(tmp_path)
    folder = tmp_path / ".t3-worktrees/issue-1"
    monkeypatch.setattr(
        "t3rig.scheduler.find_worktree", lambda *_: folder if folder.exists() else None
    )
    monkeypatch.setattr(
        "t3rig.scheduler.new_worktree", lambda *_: {"type": "worktree", "branch": "issue-1"}
    )
    runner.tick()
    reply(runner, "T3RIG DONE")
    runner.tick()
    assert runner.t3.threads[0]["worktreePath"] == str(folder)
    assert runner.t3.launched[-1]["workspaceStrategy"]["type"] == "existing_worktree"


def test_config_and_isolation(tmp_path):
    assert main(["check", str(EXAMPLE)]) == 0
    assert main(["check"]) == 0  # This repository's own tasks.yaml.
    project = load_project(EXAMPLE)
    gh = replace(project, tracker=replace(project.tracker, kind="github"))
    assert state_file(gh) != state_file(project)
    for old, new in [
        ("gitlab", "missing"),
        ("steps: [plan]", "steps: [oops]"),
        ("max_parallel: 2", "worktrees: false\nmax_parallel: 2"),
        ("review: In review", "review: Ready"),
        ("returns_to: implement", "returns_to: oops"),
        ("returns_to: implement", "returns_to: review"),
        ("waits: true", "waits: maybe"),
        ("returns_to: implement", "effort: high"),
    ]:
        path = tmp_path / "project.yaml"
        path.write_text(EXAMPLE.read_text().replace(old, new))
        with pytest.raises(TaskError):
            load_project(path)


def test_preview_and_setup(monkeypatch, capsys):
    board = FakeBoard()
    board.setup = lambda selectors: selectors
    monkeypatch.setitem(ADAPTERS, "gitlab", lambda config: board)
    assert main(["preview", str(EXAMPLE)]) == 0
    assert "#1 [Ready] Title: workflow::feature (implement → review)" in capsys.readouterr().out
    assert board.rows["1"].state == "ready" and board.notes["1"] == ["user comment"]
    assert main(["setup", str(EXAMPLE)]) == 0
    assert "Created task::research" in capsys.readouterr().out


def test_disappeared_thread_does_not_repeat_work(runner):
    runner.tick()
    runner.t3.threads.clear()
    runner.tick()
    assert runner.board.rows["1"].state == "blocked"
    assert len(runner.t3.sent) == 1


def test_cycle_is_blocked(runner):
    rows = runner.board.rows
    rows["1"] = replace(rows["1"], labels=frozenset({"task::plan"}))
    rows["2"] = replace(rows["1"], id="2")
    runner.tick()
    reply(runner, "T3RIG WAIT #2")
    reply(runner, "T3RIG WAIT #1")
    assert rows["2"].state == "blocked"
    assert "wait for each other" in runner.board.notes["2"][-1]


def history(runner):
    return [(r["task"], r["round"], r["result"]) for r in runner.history.read()]


def test_history_keeps_every_step(runner):
    runner.tick()
    reply(runner, "patched\nT3RIG DONE")
    runner.tick()
    reply(runner, "wrong\nT3RIG CHANGES")
    runner.tick()
    reply(runner, "stuck\nT3RIG BLOCKED")
    assert history(runner) == [
        ("implement", 1, "done"),
        ("review", 1, "changes"),
        ("implement", 2, "blocked"),
    ]
    first = runner.history.read()[0]
    assert (
        first["link"].startswith("http://t3/") and first["started"] and "patched" in first["text"]
    )
    with open(runner.history.path, "a") as handle:
        handle.write('{"half')
    assert len(runner.history.read()) == 3


def test_any_step_can_be_a_check_or_wait(runner):
    """Behaviour comes from `returns_to` and `waits`, not from a task's name."""
    tasks = runner.project.tasks
    renamed = {
        "build": replace(tasks["implement"], name="build"),
        "security": replace(tasks["review"], name="security", returns_to="build"),
        "review": replace(tasks["research"], name="review"),
    }
    flow = replace(runner.project.workflows["feature"], steps=("build", "security", "review"))
    runner.project = replace(runner.project, tasks=renamed, workflows={"feature": flow})
    board, t3 = runner.board, runner.t3
    runner.tick()
    assert "T3RIG CHANGES" not in t3.sent[-1][1] and "T3RIG WAIT" not in t3.sent[-1][1]
    reply(runner, "T3RIG DONE")
    assert board.rows["1"].state == "review"
    runner.tick()
    assert "T3RIG CHANGES (send it back to build" in t3.sent[-1][1]
    reply(runner, "T3RIG CHANGES")
    assert board.rows["1"].state == "running"
    runner.tick()
    reply(runner, "T3RIG DONE")
    runner.tick()
    reply(runner, "T3RIG DONE")
    assert board.rows["1"].state == "running"  # Named review, but it can't send work back.
    runner.tick()
    reply(runner, "T3RIG CHANGES")
    assert board.rows["1"].state == "blocked"


def test_one_failing_card_does_not_stall_the_others(runner):
    rows = runner.board.rows
    rows["2"] = replace(rows["1"], id="2")
    runner.project = replace(runner.project, parallel=2)
    comments = runner.board.comments

    def broken(card_id):
        if card_id == "1":
            raise TrackerError("offline")
        return comments(card_id)

    runner.board.comments = broken
    with pytest.raises(TrackerError):
        runner.tick()
    assert len(runner.t3.sent) == 1
    runner.board.comments = comments
    runner.tick()
    assert len(runner.t3.sent) == 2


def test_moving_a_card_out_of_the_columns_withdraws_it(runner):
    runner.tick()
    runner.board.rows["1"] = replace(runner.board.rows["1"], state=None)
    runner.tick()
    assert not runner.runs and history(runner) == [("implement", 1, "withdrawn")]


def test_cards_can_have_keys_for_ids(runner):
    rows = runner.board.rows
    rows.clear()
    rows["APP-1"] = Card("APP-1", "Plan", "", "url", frozenset({"task::plan"}), "ready")
    rows["APP-2"] = Card("APP-2", "Child", "", "url", frozenset({"task::research"}), None)
    runner.tick()
    reply(runner, "T3RIG WAIT APP-2")
    assert runner.runs["APP-1"]["children"] == ["APP-2"]


def test_wrong_settings_block_the_card(runner):
    runner.t3.applied_mode = "full-access"
    runner.tick()
    assert runner.board.rows["1"].state == "blocked" and not runner.t3.sent
    assert "wanted mode auto-accept-edits" in runner.board.notes["1"][-1]
    assert runner.t3.archived
