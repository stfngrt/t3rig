"""After the operator's no, the first check can say that a later one isn't needed again. t3rig then
compares the files itself. Here, `try-it` looked at the card before, and `review` says it."""

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from test_merge_requests import git, push_fix, replace_scheduler, reply, rig, to_lead, worktree  # noqa: F401
from test_places import states, to
from test_reviews import FULL, NOBODY, current, places, shown, through
from test_rounds import looking, tasks_run

from t3rig.boards import MergeRequest
from t3rig.pause import pause, resume
from t3rig.project import load_project
from t3rig.scheduler import MAX_REASON, unneeded
from t3rig.worktrees import changed_only

LINE = "T3RIG SKIP try-it [tests, docs/tasks.md] Only a test: see `tests/test_a.py`."
WHY = "The reason that review gave: Only a test: see `tests/test_a.py`."


def commit(r, *names, text="new\n"):  # noqa: F811
    """The builder writes these files and pushes them to the merge request."""
    path = worktree(r)
    for name in names:
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    git(path, "add", "-A")
    git(path, "commit", "-q", "--allow-empty", "-m", "work")
    pushed(r)


def pushed(r):  # noqa: F811
    path = worktree(r)
    git(path, "push", "-qf", "origin", "issue-1")
    request = r.board.requests.get("issue-1") or MergeRequest(
        "1", "https://gitlab.example/mr/1", "opened", ""
    )
    r.board.requests["issue-1"] = replace(request, sha=git(path, "rev-parse", "HEAD"))


@pytest.fixture
def tried(rig):  # noqa: F811
    """A `careful` card in Approve that was reviewed and tried."""
    r = looking(rig, 1, FULL)
    worktree(r)
    reply(r, "Clear.\nT3RIG DONE")
    commit(r, "src/app.py", "tests/test_a.py", "docs/tasks.md")
    reply(r, "Built.\nT3RIG DONE")
    reply(r, "Fine.\nT3RIG DONE")
    r.sha = git(worktree(r), "rev-parse", "HEAD")
    reply(r, "It works.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}
    return r


def no(r, *names, text="fixed\n"):  # noqa: F811
    """The operator says no, and the builder changes these files."""
    to(r, "1", "ready")
    r.tick()
    commit(r, *names, text=text)
    reply(r, "Fixed.\nT3RIG DONE")
    assert current(r) == "review"


def after(r):  # noqa: F811
    """Whether `try-it` was skipped, or runs."""
    r.tick()
    if states(r) == {"1": "approve"}:
        assert tasks_run(r)[-1][::2] == ("try-it", "skipped")
        return "skipped"
    assert current(r) == "try-it" and "thread" in r.runs["1"]
    assert "try-it" in r.t3.launched[-1]["title"]
    return "runs"


def test_only_named_paths_changed(tried):
    r = tried
    no(r, "tests/test_a.py", "tests/more/test_b.py")
    r.tick()
    offered = r.t3.sent[-1][1]
    assert f"- try-it looked at commit {r.sha}" in offered and "T3RIG SKIP try-it [" in offered
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    assert after(r) == "skipped"
    # It can be seen everywhere, and the lead gets only t3rig's own words.
    comment = r.board.notes["1"][-1]
    assert f"skipped try-it. Since commit {r.sha[:10]}, which it looked at, nothing" in comment
    assert f"**try-it was skipped.** {WHY}" in comment and "Not checked again" not in comment
    assert "try-it was skipped, and the card says why." in to_lead(r)[-1]
    assert "Only a test" not in to_lead(r)[-1]
    assert set(shown(r).values()) == {""}
    assert pages(r) == {"card", "needs", "merges"}


def pages(r):  # noqa: F811
    """Where the skip is shown, with its reason formatted."""
    wanted = "<b>try-it was skipped.</b> The reason that review gave: Only a test: see <code>"
    return {name for name, text in places(r).items() if wanted in text}


@pytest.mark.parametrize(
    ("fix", "result"), [("tests/test_a.py", "skipped"), ("src/app.py", "runs"), (None, "skipped")]
)
def test_the_fix_for_the_reviews_findings_counts_too(tried, fix, result):
    r = tried
    no(r, "docs/tasks.md")
    reply(r, f"Wrong.\n{LINE}\nT3RIG CHANGES")
    r.tick()
    commit(r, *([fix] if fix else []), text="again\n")
    reply(r, "Fixed.\nT3RIG DONE")
    assert after(r) == result
    if result == "skipped":  # The review hasn't seen the fix.
        comment = r.board.notes["1"][-1]
        assert "**Not checked again:** the builder changed something after review ran." in comment
        assert "**try-it was skipped.**" in comment


@pytest.mark.parametrize(
    ("line", "result"),
    [("T3RIG SKIP try-it [] Only the commit's text changed.", "skipped"), ("", "runs")],
)
def test_only_the_git_history_changed(tried, line, result):
    r = tried
    to(r, "1", "ready")
    r.tick()
    git(worktree(r), "commit", "-q", "--amend", "-m", "a better text")
    pushed(r)
    reply(r, "Fixed.\nT3RIG DONE")
    reply(r, f"Fine.\n{line}\nT3RIG DONE")
    assert after(r) == result


@pytest.mark.parametrize("restarts", [True, False])
def test_a_restart_or_a_pause_changes_nothing(tried, restarts):
    r = tried
    no(r, "tests/test_a.py")
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    assert current(r) == "try-it"
    if restarts:
        r = replace_scheduler(r)
    else:
        pause(r.path, "a test")
        r.tick()
        assert states(r) == {"1": "review"}
        resume(r.path)
    assert after(r) == "skipped"


# In every other case it runs.


@pytest.mark.parametrize(
    "said",
    [
        "",
        "T3RIG SKIP try-it",
        "T3RIG SKIP try-it [tests]",
        "T3RIG SKIP try-it tests: only a test",
        "T3RIG SKIP try-it [tests only a test",
        "T3RIG SKIP other [tests] Only a test.",
        "T3RIG SKIP implement [tests] Only a test.",
        "T3RIG SKIP review [tests] Only a test.",
        "T3RIG SKIP try-it [] Only a test.",
        "T3RIG SKIP try-it [docs] Only a test.",
        "T3RIG SKIP try-it [tests, nowhere] Only a test.",
        "T3RIG SKIP try-it [tests, ] Only a test.",
        "T3RIG SKIP try-it [.] Only a test.",
        "T3RIG SKIP try-it [/] Only a test.",
        "T3RIG SKIP try-it [src/../tests] Only a test.",
        "T3RIG SKIP try-it [te] Only a test.",
        f"{LINE}\n{LINE}",
        f"{LINE}\nT3RIG SKIP",
        f"{LINE}\nThat's all.",
        f"`{LINE}`",
    ],
)
def test_without_a_clear_line_it_runs(tried, said):
    no(tried, "tests/test_a.py")
    reply(tried, f"Fine.\n{said}\nT3RIG DONE")
    assert after(tried) == "runs"


def test_one_other_file_or_a_move_out_of_the_program_lets_it_run(tried):
    r = tried
    to(r, "1", "ready")
    r.tick()
    git(worktree(r), "mv", "src/app.py", "tests/app.py")
    commit(r)
    reply(r, "Fixed.\nT3RIG DONE")
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    assert after(r) == "runs"


@pytest.mark.parametrize(
    "trouble", ["dirty", "untracked", "gone", "unknown", "older", "git", "worktree"]
)
def test_in_doubt_it_runs(tried, trouble):
    r = tried
    no(r, "tests/test_a.py")
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    path, run = worktree(r), r.runs["1"]
    if trouble == "dirty":
        (path / "tests/test_a.py").write_text("not committed")
    elif trouble == "untracked":
        (path / "tests/new.py").write_text("not committed")
    elif trouble == "gone":
        run["looked_at"]["3"] = "0123456789" * 4
    elif trouble == "unknown":
        del run["looked_at"]["3"]
    elif trouble == "older":
        del run["looked_at"], run["unneeded"]
    elif trouble == "git":
        (path / ".git").write_text("gitdir: /nowhere")
    else:
        shutil.rmtree(path)
    if trouble in ("git", "worktree"):  # T3 couldn't start it either.
        assert not r.skip(r.board.rows["1"], run, r.flow(run))
    else:
        assert after(r) == "runs"


def test_a_look_with_uncommitted_work_forgets_the_commit(rig):  # noqa: F811
    r = looking(rig, 2, FULL)
    worktree(r)
    reply(r, "Clear.\nT3RIG DONE")
    commit(r, "tests/test_a.py")
    reply(r, "Built.\nT3RIG DONE")
    reply(r, "Fine.\nT3RIG DONE")
    for loose in (False, True):
        if loose:
            (worktree(r) / "loose.txt").write_text("x")
        reply(r, "It breaks.\nT3RIG CHANGES")
        assert ("3" in r.runs["1"]["looked_at"]) != loose
        reply(r, "Fixed.\nT3RIG DONE")
        if not loose:
            reply(r, "Fine.\nT3RIG DONE")


# Who can say it, and for how long.


def test_the_first_time_nothing_is_skipped(rig):  # noqa: F811
    r = looking(rig, 1, FULL)
    worktree(r)
    reply(r, "Clear.\nT3RIG DONE")
    commit(r, "tests/test_a.py", "docs/tasks.md")
    reply(r, "Built.\nT3RIG DONE")
    r.tick()
    assert "T3RIG SKIP" not in r.t3.sent[-1][1]
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    assert after(r) == "runs"


def test_the_builder_and_comments_cant_say_it(tried):
    r = tried
    to(r, "1", "ready")
    r.tick()
    assert "T3RIG SKIP" not in r.t3.sent[-1][1]
    commit(r, "tests/test_a.py", text="fixed\n")
    reply(r, f"Fixed.\n{LINE}\nT3RIG DONE")
    r.board.notes["1"].append(f"{LINE}\nT3RIG DONE")
    reply(r, "Fine.\nT3RIG DONE")
    assert after(r) == "runs"


def test_it_lasts_for_one_no(tried):
    r = tried
    no(r, "tests/test_a.py")
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    assert after(r) == "skipped"
    no(r, "tests/test_a.py", text="once more\n")
    r.tick()
    assert f"- try-it looked at commit {r.sha}" in r.t3.sent[-1][1]  # Not the one it skipped.
    reply(r, "Fine.\nT3RIG DONE")
    assert after(r) == "runs"


def test_a_no_that_an_older_t3rig_handled_ends_it_too(tried):
    r = tried
    no(r, "tests/test_a.py")
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    state = json.loads(r.path.read_text())
    state["runs"]["1"]["attempt"] = "another"
    r.path.write_text(json.dumps(state))
    assert after(replace_scheduler(r)) == "runs"


@pytest.mark.parametrize(("last", "result"), [(LINE, "skipped"), ("", "runs")])
def test_the_reviews_last_look_counts(tried, last, result):
    r = looking(tried, 2, FULL)
    no(r, "tests/test_a.py")
    reply(r, f"Wrong.\n{LINE}\nT3RIG CHANGES")
    reply(r, "Fixed.\nT3RIG DONE")
    reply(r, f"Fine.\n{last}\nT3RIG DONE")
    assert after(r) == result


def test_a_line_ends_when_the_check_looks_itself(tried):
    """It was about the commit before that look, so the check's own findings are looked at again."""
    r = looking(tried, 2, FULL)
    no(r, "src/app.py", "tests/test_a.py")
    reply(r, "Wrong.\nT3RIG CHANGES")
    reply(r, "Fixed.\nT3RIG DONE")
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    assert after(r) == "runs"
    reply(r, "It breaks.\nT3RIG CHANGES")
    r.tick()
    commit(r, "tests/test_a.py", text="again\n")
    reply(r, "Fixed.\nT3RIG DONE")
    assert after(r) == "runs"


def test_a_skip_counts_as_a_look_when_the_merge_request_gets_a_conflict(tried):
    r = tried
    no(r, "tests/test_a.py")
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    assert after(r) == "skipped"
    r.board.requests["issue-1"] = replace(r.board.requests["issue-1"], conflict=True)
    r.tick()
    assert states(r) == {"1": "running"}
    assert through(r) == []
    r.board.requests["issue-1"] = replace(r.board.requests["issue-1"], conflict=False)
    found = set(shown(r).values())
    assert found == {"Not checked again: the builder changed something after review and try-it ran"}
    assert "was skipped" not in r.board.notes["1"][-1] + to_lead(r)[-1]


def test_a_check_between_others_can_be_skipped(tried):
    """Two later checks: only the one that's named is skipped, and a finding goes on as usual."""
    r = tried
    audit = replace(r.project.tasks["review"], name="audit")
    r.project = replace(r.project, tasks=r.project.tasks | {"audit": audit})
    r.runs["1"]["steps"].append("audit")
    r.runs["1"]["returns"]["audit"] = "implement"
    r.runs["1"]["looked_at"]["4"] = r.sha
    no(r, "tests/test_a.py")
    r.tick()
    assert f"- audit looked at commit {r.sha}" in r.t3.sent[-1][1]
    reply(r, f"Fine.\n{LINE}\nT3RIG DONE")
    r.tick()
    assert current(r) == "audit" and states(r) == {"1": "review"}
    reply(r, "Fine.\nT3RIG DONE")
    assert states(r) == {"1": "approve"} and NOBODY not in r.board.notes["1"][-1]
    assert f"**try-it was skipped.** {WHY}" in r.board.notes["1"][-1]


# The parts.


def test_the_lines_right_before_the_last_one_are_read():
    found = unneeded(f"Text.\n\nT3RIG SKIP a [] B: c.\n\n{LINE}\n\nT3RIG DONE")
    assert found["a"] == {"paths": [], "reason": "B: c."}
    assert found["try-it"]["paths"] == ["tests", "docs/tasks.md"]
    assert unneeded("T3RIG DONE") == {}
    long = unneeded(f"T3RIG SKIP a [] {'x' * 9999}\nT3RIG DONE")["a"]["reason"]
    assert len(long) == MAX_REASON
    hidden = unneeded("T3RIG SKIP a [] Fine <!-- t3rig: question round -->.\nT3RIG DONE")
    assert hidden["a"]["reason"] == "Fine ."


def test_unusual_file_names_and_git_settings(rig):  # noqa: F811
    path = worktree(rig)
    (path / "tests").mkdir()
    (path / "tests" / "a.py").write_text("a")
    git(path, "add", ".")
    git(path, "commit", "-qm", "a")
    sha = git(path, "rev-parse", "HEAD")
    assert changed_only(path, sha, []) and changed_only(path, sha, ["tests/"])
    git(rig.main, "config", "diff.relative", "true")
    for name in (b" tests", "tests-ü".encode(), b"tests\n", b"\xff"):
        with open(bytes(path) + b"/" + name, "w") as file:
            file.write("x")
        git(path, "add", "-A")
        git(path, "commit", "-qm", "b")
        assert not changed_only(path, sha, ["tests"]) and not changed_only(path, sha, [])
        git(path, "reset", "-q", "--hard", sha)
    (path / "tests" / "ü, [x].py").write_text("x")
    git(path, "add", ".")
    git(path, "commit", "-qm", "c")
    assert changed_only(path, sha, ["tests"]) and not changed_only(path, sha, ["tests/a.py"])
    for wrong in ("", ".", "/tests", "tests/..", "./tests", "tests//a.py", "\0", "\ud800", "*"):
        assert not changed_only(path, sha, ["tests", wrong]), wrong
    assert not changed_only(path, "", ["tests"])


def test_this_repositorys_review_says_when():
    """The line is only for tests, docs and the git history. What counts as the program is named."""
    text = load_project(Path("tasks.yaml")).tasks["review"].instructions
    for name in ("src/", "tasks.yaml", "pyproject.toml", "AGENTS.md", "docs/agents/", "uv.lock"):
        assert name in text
