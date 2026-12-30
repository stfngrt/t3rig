"""`reviews` in a workflow: how often each of its checks looks at a card, and what the
operator is told when nobody looked, or not after the last change."""

import json
import re
from dataclasses import replace

import pytest

from t3rig.config.project import load_project
from t3rig.pages.merges import Listing
from t3rig.pages.page import BoardServer
from t3rig.pages.snapshot import snapshot
from t3rig.services.boards import MergeRequest
from t3rig.t3.threads import TaskError
from t3rig.work.pause import pause, resume
from t3rig.work.scheduler import preview
from tests.store.test_finished import step
from tests.work.test_merge_requests import (  # noqa: F401
    TASKS,
    git,
    push_fix,
    replace_scheduler,
    reply,
    reviewing,
    rig,
    to_lead,
    worktree,
)
from tests.work.test_places import at_work, states, to
from tests.work.test_rounds import looking, tasks_run
from tests.work.test_scheduler import FakeBoard

FULL = ("ready-check", "implement", "review", "try-it")
NOBODY = "Nobody reviewed this."
AGAIN = "Not checked again:"


def number(r, reviews):  # noqa: F811
    """Someone changes the number."""
    flow = replace(r.project.workflows["change"], reviews=reviews)
    r.project = replace(r.project, workflows=r.project.workflows | {"change": flow})


def label(r, *labels):  # noqa: F811
    r.board.rows["1"] = replace(r.board.rows["1"], labels=frozenset(labels))


def built(r):  # noqa: F811
    """The builder pushes something and is done. The first time, it opens the merge request."""
    path = worktree(r)
    if "issue-1" not in r.board.requests:
        r.board.requests["issue-1"] = MergeRequest("1", "https://gitlab.example/mr/1", "opened", "")
    push_fix(r)
    assert path.exists()
    reply(r, "Built.\nT3RIG DONE")


def current(r):  # noqa: F811
    """The step that's at work or next."""
    run = r.runs["1"]
    return run["steps"][run["step"]] if run["step"] < len(run["steps"]) else None


def through(r, finds=True, restart=False):  # noqa: F811
    """Take the card to Approve. Each check finds something at every look, or never. Returns the
    checks that ran, in order."""
    before = len(tasks_run(r))
    for _ in range(40):
        if restart:
            r = replace_scheduler(r)
        if "1" not in r.runs:
            r.tick()
        if states(r)["1"] not in {"running", "review"}:
            break
        if "thread" not in r.runs["1"]:
            r.tick()
            continue
        step = current(r)
        if step == "implement":
            built(r)
        elif step == "ready-check":
            worktree(r)
            reply(r, "Clear.\nT3RIG DONE")
        else:
            reply(r, f"{step} says so.\nT3RIG {'CHANGES' if finds else 'DONE'}")
    assert states(r) == {"1": "approve"}
    return [x[0] for x in tasks_run(r)[before:] if x[0] in {"review", "try-it"}]


def places(r):  # noqa: F811
    """What's in each place that can say something about the review."""
    r.cards = dict(r.board.rows)  # As a poll finds them, also after a restart.
    server = BoardServer(r, 30)
    listed = [replace(m, title="It", branch="issue-1") for m in r.board.requests.values()]
    listed = [replace(m, opened="2026-12-29T09:00:00+00:00", mergeable=True) for m in listed]
    server.listing = Listing(listed, "2026-12-29T09:00:00+00:00")
    return {
        "comment": r.board.notes["1"][-1].replace("**", ""),
        "lead": to_lead(r)[-1],
        "card": server.fragment("card", "1"),
        "needs": server.fragment("needs"),
        "merges": server.fragment("merges"),
    }


def shown(r):  # noqa: F811
    """What each place says about the review: "" or the note."""
    found = {}
    for place, text in places(r).items():
        match = re.search(rf"{re.escape(NOBODY)}|{AGAIN}[^.<]*", text)
        found[place] = match[0] if match else ""
    return found


def said(r):  # noqa: F811
    """The note, which is the same in every place."""
    found = shown(r)
    assert len(set(found.values())) == 1, found
    return found["comment"]


def not_again(*checks):
    return f"{AGAIN} the builder changed something after {' and '.join(checks)} ran"


BOTH = not_again("review", "try-it")


@pytest.mark.parametrize(
    ("reviews", "looks", "note", "restart"),
    [
        (0, [], NOBODY, False),
        (1, ["review", "try-it"], BOTH, False),
        (3, ["review"] * 3 + ["try-it"] * 3, BOTH, True),
    ],
)
def test_each_check_looks_so_many_times_and_the_card_goes_on(rig, reviews, looks, note, restart):  # noqa: F811
    r = looking(rig, reviews, FULL)
    assert through(r, restart=restart) == looks
    r = replace_scheduler(r)
    assert said(r) == note
    assert "limit" not in " ".join(r.board.notes["1"])


def test_checks_that_find_nothing_look_once_and_leave_no_note(rig):  # noqa: F811
    r = looking(rig, 2, FULL)
    assert through(r, finds=False) == ["review", "try-it"] and said(r) == ""


def test_a_look_after_the_last_change_leaves_no_note(rig):  # noqa: F811
    r = looking(rig, 2)
    reviewing(r)
    reply(r, "Wrong.\nT3RIG CHANGES")
    assert through(r, finds=False) == ["review"] and said(r) == ""


# A no, and a merge request that can't be merged.


@pytest.mark.parametrize(
    ("reviews", "after_a_no", "after_a_conflict"),
    [(0, [], []), (1, ["review", "try-it"], []), (2, ["review", "try-it"], ["review", "try-it"])],
)
def test_a_no_and_a_conflict(rig, reviews, after_a_no, after_a_conflict):  # noqa: F811
    r = looking(rig, reviews, FULL)
    through(r)
    for _ in range(2):
        r.board.requests["issue-1"] = replace(r.board.requests["issue-1"], conflict=True)
        r.tick()
        assert states(r) == {"1": "running"}
        assert through(r, finds=False) == after_a_conflict
        assert said(r) == {0: NOBODY, 1: BOTH, 2: ""}[reviews]
        to(r, "1", "ready")
        r.tick()
        assert through(r, finds=False) == after_a_no
        assert said(r) == ("" if reviews else NOBODY)


def test_a_check_from_before_the_no_isnt_forgotten(rig):  # noqa: F811
    r = looking(rig, 1)
    through(r, finds=False)
    number(r, 0)
    to(r, "1", "ready")
    r.tick()
    assert through(r) == [] and said(r) == not_again("review")


# The number changes while the card is at work.


@pytest.mark.parametrize(
    ("before", "after", "looks"),
    [(1, 0, []), (0, 2, ["review"] * 2)],
)
def test_the_number_changes_while_the_builder_works(rig, before, after, looks):  # noqa: F811
    r = looking(rig, before)
    worktree(r)
    reply(r, "Clear.\nT3RIG DONE")
    r.tick()
    assert current(r) == "implement" and "thread" in r.runs["1"]
    number(r, after)
    assert through(r) == looks


@pytest.mark.parametrize(("after", "looks"), [(0, 1), (3, 3)])
def test_the_number_changes_while_a_check_works(rig, after, looks):  # noqa: F811
    r = looking(rig, 2)
    reviewing(r)
    r.tick()
    at_work(r, "1")
    thread = r.runs["1"]["thread"]
    number(r, after)
    r.tick()
    assert r.runs["1"]["thread"] == thread  # It finishes, and its findings are fixed.
    assert through(r) == ["review"] * looks
    assert [x[0] for x in tasks_run(r)][-1] == "implement"


def test_a_check_that_hasnt_started_is_left_out(rig):  # noqa: F811
    r = looking(rig, 1, FULL)
    reviewing(r)
    pause(r.path, "a test")
    number(r, 0)
    r.tick()
    assert states(r) == {"1": "review"}
    resume(r.path)
    r = replace_scheduler(r)
    r.tick()
    assert states(r) == {"1": "approve"} and said(r) == NOBODY
    note = r.board.notes["1"][-1]
    assert "t3rig: left out review and try-it, because `reviews` is now 0." in note


def test_a_card_from_an_older_t3rig_goes_on(rig):  # noqa: F811
    """Its `checked` has each check that ran, and an older one can read ours."""
    r = looking(rig, 2)
    reviewing(r)
    reply(r, "Wrong.\nT3RIG CHANGES")
    state = json.loads(r.path.read_text())
    assert state["runs"]["1"]["checked"] == [2]
    state["runs"]["1"] |= {"skipped": [], "free": 1}
    r.path.write_text(json.dumps(state))
    r = replace_scheduler(r)
    assert through(r) == ["review"] and said(r) == not_again("review")
    assert json.loads(r.path.read_text())["runs"]["1"]["checked"] == [2, 2]


@pytest.mark.parametrize(
    ("flow", "note"), [("workflow::change", not_again("review")), ("workflow::gone", NOBODY)]
)
def test_a_reopened_card_whose_first_steps_lack_facts_still_says_it(rig, flow, note):  # noqa: F811
    """Steps are kept for good, also those from before t3rig kept `facts` with them."""
    r = looking(rig, 0)
    for task in ("implement", "review", "taken-out"):
        r.history.add(step("1", workflow=flow, task=task, thread=f"old-{task}"))
    assert through(r) == []
    for _ in range(2):
        r.tick()
    assert states(r) == {"1": "approve"} and said(r) == note


# Other workflows.


def spec_first(r, reviews):  # noqa: F811
    """`spec`, with a check, comes before `change`."""
    tasks, flows = r.project.tasks, r.project.workflows
    tasks = tasks | {
        "spec": replace(tasks["implement"], name="spec", writes_spec=True),
        "challenge": replace(tasks["review"], name="challenge", returns_to="spec"),
    }
    spec = replace(flows["change"], steps=("spec", "challenge"), then="change", reviews=reviews)
    r.project = replace(r.project, tasks=tasks, workflows=flows | {"spec": spec})
    label(r, "workflow::spec")
    worktree(r)
    return r


@pytest.mark.parametrize(
    ("reviews", "finds", "note"),
    [(0, False, NOBODY), (1, True, not_again("challenge")), (1, False, "")],
)
def test_a_spec_that_waits_for_approval(rig, reviews, finds, note):  # noqa: F811
    r = spec_first(rig, reviews)
    reply(r, "## Summary\nBlue.\nT3RIG DONE")
    if reviews:
        reply(r, f"Hm.\nT3RIG {'CHANGES' if finds else 'DONE'}")
    if finds:
        reply(r, "## Summary\nGreen.\nT3RIG DONE")
    assert states(r) == {"1": "blocked"} and "approval is needed" in r.board.notes["1"][-1]
    assert "a spec waits for approval" in to_lead(r)[-1]
    found = shown(replace_scheduler(r))
    assert found.pop("merges") == "" and set(found.values()) == {note}
    # Its check looked at the spec, not at what's built from it.
    number(r, 0)
    to(r, "1", "ready")
    r.tick()
    assert through(r) == [] and said(r) == NOBODY


def test_a_workflow_without_checks(rig):  # noqa: F811
    r = looking(rig, 2, ("implement",))
    assert through(r) == [] and said(r) == NOBODY


def test_a_card_tagged_for_a_check_runs_it_once(rig):  # noqa: F811
    r = looking(rig, 0)
    label(r, "task::review")
    worktree(r)
    reply(r, "Fine.\nT3RIG DONE")
    assert [x[0] for x in tasks_run(r)] == ["review"] and states(r) == {"1": "done"}


def test_findings_with_nowhere_to_go_still_stop_a_card(rig):  # noqa: F811
    label(rig, "task::review")
    worktree(rig)
    reply(rig, "Wrong.\nT3RIG CHANGES")
    assert states(rig) == {"1": "blocked"} and "No valid result" in rig.board.notes["1"][-1]


@pytest.mark.parametrize(("reviews", "first"), [(0, "implement"), (1, "review")])
def test_a_check_can_be_the_first_step(rig, reviews, first):  # noqa: F811
    r = looking(rig, reviews, ("review", "implement"))
    worktree(r)
    r.tick()
    assert current(r) == first
    assert states(r) == {"1": "running" if first == "implement" else "review"}
    assert r.runs["1"]["steps"] == ["review", "implement"]
    assert through(r, finds=False) == ["review"][: reviews or 0]
    assert said(r) == (not_again("review") if reviews else NOBODY)  # Built after it looked.


def test_a_check_is_never_the_builder(rig):  # noqa: F811
    """`audit` sends the card back to `review`, which is left out: a no still reaches a builder."""
    r = looking(rig, 0, ("implement", "review", "audit"))
    audit = replace(r.project.tasks["review"], name="audit", returns_to="review")
    r.project = replace(r.project, tasks=r.project.tasks | {"audit": audit})
    through(r)
    to(r, "1", "ready")
    r.tick()
    assert states(r) == {"1": "running"} and current(r) == "implement" and "1" in r.places
    number(r, 1)
    built(r)
    reply(r, "Fine.\nT3RIG DONE")
    reply(r, "Wrong.\nT3RIG CHANGES")  # `review` can't look again, so the builder fixes it.
    assert current(r) == "implement"


@pytest.mark.parametrize("work", [True, False])
def test_without_merge_requests_done_says_it_only_with_changes(rig, work):  # noqa: F811
    r = looking(rig, 0)
    r.project = replace(r.project, merge_requests=False)
    path = worktree(r)
    reply(r, "Clear.\nT3RIG DONE")
    if work:
        (path / "new.txt").write_text("new")
    reply(r, "Built.\nT3RIG DONE")
    assert states(r) == {"1": "done"}
    assert (NOBODY in r.board.notes["1"][-1].replace("**", "")) == work
    assert (NOBODY in to_lead(r)[-1]) == work


def test_without_worktrees_done_always_says_it(rig):  # noqa: F811
    r = looking(rig, 0, ("implement",))
    r.project = replace(r.project, merge_requests=False, worktrees=False)
    reply(r, "Built.\nT3RIG DONE")
    assert states(r) == {"1": "done"} and NOBODY in to_lead(r)[-1]


# What the pages say of the steps to come.


def test_checks_that_wont_run_arent_shown(rig):  # noqa: F811
    r = looking(rig, 0, FULL)

    def steps():
        board = snapshot(r)
        return [s["task"] for c in board["columns"] for card in c["cards"] for s in card["steps"]]

    r.cards = {"1": r.board.rows["1"]}
    assert steps() == ["ready-check", "implement"]
    r.tick()
    assert steps() == ["ready-check", "implement"]
    number(r, 1)
    assert steps() == list(FULL)
    board = FakeBoard()
    assert "(ready-check → implement → review → try-it)" in preview(r.project, board)[0]
    number(r, 0)
    assert "(ready-check → implement)" in preview(r.project, board)[0]


# tasks.yaml.


def load(tmp_path, extra, steps="[implement, review, audit]"):
    text = TASKS.replace(
        "workflows:\n",
        "  audit: {provider: codex, returns_to: implement, instructions: Audit it.}\nworkflows:\n",
    )
    path = tmp_path / "tasks.yaml"
    path.write_text(re.sub(r"  change: .*", f"  change: {{steps: {steps}{extra}}}", text))
    return load_project(path).workflows["change"].reviews


@pytest.mark.parametrize(
    ("extra", "reviews"),
    [
        ("", 2),
        (", reviews: 0", 0),
        (", reviews: 5", 5),
    ],
)
def test_how_often_checks_look(tmp_path, extra, reviews):
    assert load(tmp_path, extra) == reviews


@pytest.mark.parametrize(
    ("extra", "why"),
    [
        (", max_review_rounds: 2", "change: max_review_rounds doesn't count .* Use reviews"),
        (", reviews: 1, check_once: [review]", "change: check_once doesn't count .* Use reviews"),
        *((f", reviews: {n}", "0 or more") for n in ("-1", "1.5", "true", "null", "many")),
    ],
)
def test_a_wrong_number_is_refused(tmp_path, extra, why):
    with pytest.raises(TaskError, match=why):
        load(tmp_path, extra)


def test_a_workflow_of_only_checks_needs_a_look(tmp_path):
    assert load(tmp_path, ", reviews: 1", "[review, audit]") == 1
    with pytest.raises(TaskError, match="all of its steps are checks"):
        load(tmp_path, ", reviews: 0", "[review, audit]")


# Findings are never dropped.


def audited(r, reviews, *steps):  # noqa: F811
    """`audit` sends the card back to `review`, which is a check too."""
    r = looking(r, reviews, steps)
    audit = replace(r.project.tasks["review"], name="audit", returns_to="review")
    r.project = replace(r.project, tasks=r.project.tasks | {"audit": audit})
    worktree(r)
    return r


def test_findings_that_no_step_can_fix_stop_the_card(rig):  # noqa: F811
    r = audited(rig, 1, "review", "audit")
    reply(r, "Fine.\nT3RIG DONE")
    reply(r, "It breaks.\nT3RIG CHANGES")
    note = r.board.notes["1"][-1]
    assert states(r) == {"1": "blocked"} and "It breaks." in note
    assert "No step is left that can fix these findings" in note
    assert "no step is left that can fix a check's findings" in to_lead(r)[-1]


@pytest.mark.parametrize(
    ("steps", "state"),
    [(("review", "audit"), "blocked"), (("implement", "review", "audit"), "running")],
)
def test_findings_outlast_a_lower_number(rig, steps, state):  # noqa: F811
    """`review` could look again, but the number drops before it starts."""
    r = audited(rig, 2, *steps)
    if "implement" in steps:
        built(r)
    reply(r, "Fine.\nT3RIG DONE")
    reply(r, "It breaks.\nT3RIG CHANGES")
    assert current(r) == "review" and "thread" not in r.runs["1"]
    number(r, 1)
    r = replace_scheduler(r)
    r.tick()
    assert states(r) == {"1": state}
    if state == "running":
        r.tick()
        assert current(r) == "implement" and "It breaks." in r.t3.sent[-1][1]
    else:
        assert "no step is left that can fix a check's findings" in to_lead(r)[-1]


@pytest.mark.parametrize(("commits", "gone"), [(True, "remote"), (False, "head")])
def test_a_card_is_done_where_t3rig_cant_compare(rig, commits, gone):  # noqa: F811
    """Without a remote, or if git doesn't know its default branch, the note is there to be safe."""
    r = looking(rig, 0, ("implement",))
    r.project = replace(r.project, merge_requests=False)
    path = worktree(r)
    if commits:
        git(path, "commit", "-q", "--allow-empty", "-m", "work")
    if gone == "remote":
        git(r.main, "remote", "remove", "origin")
    else:
        git(r.main, "remote", "set-head", "origin", "--delete")
    reply(r, "Built.\nT3RIG DONE")
    assert states(r) == {"1": "done"} and NOBODY in to_lead(r)[-1]
