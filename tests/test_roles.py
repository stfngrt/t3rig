"""Creating, copying, changing and removing roles and workflows on the pages: what's written, what's
refused, and how cards at work go on. How the text is written is in test_tasks_file.py."""

import json
import re
from dataclasses import replace
from html import unescape
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_devices import Rig as Paired
from test_merge_requests import (  # noqa: F401
    TASKS,
    git,
    push_fix,
    reply,
    reviewing,
    rig,
    to_lead,
    worktree,
)
from test_pause import CHANGE
from test_places import states
from test_scheduler import runner  # noqa: F401
from test_settings import both, edit, page, restart, text_of
from test_tasks_file import LONG, differing

from t3rig import settings
from t3rig.boards import Card
from t3rig.cli import main
from t3rig.page import BoardServer, create_app
from t3rig.project import load_project
from t3rig.threads import TaskError

ROLE = {"provider": "codex", "instructions": "Look twice."}
NEW = "/api/settings/create"


@pytest.fixture
def board(rig):  # noqa: F811
    """A project whose board has been read, without a card."""
    rig.board.rows.clear()
    rig.tick()
    return rig


def ok(answer):
    assert answer.status_code == 200, answer.text
    return answer.json()


def no(r, address, body, client=None, status=400):
    """It's refused, and nothing is saved. Returns the reason."""
    before, used = text_of(r), r.project
    answer = (client or page(r)).post(address, json=body)
    assert answer.status_code == status, answer.text
    assert (text_of(r), r.project) == (before, used)
    return answer.json()["detail"]


def agree(r, address, body):
    """It asks first and saves nothing, and does it after a yes. Returns what it asked."""
    asked = no(r, address, body, status=409)
    agreed = page(r).post(address, json=body).json()["agreed"]
    assert no(r, address, body | {"agreed": "Something else"}, status=409) == asked
    ok(page(r).post(address, json=body | {"agreed": agreed}))
    return asked


def create(r, kind, name, fields, like=None):
    return ok(page(r).post(NEW, json=new(kind, name, fields, like)))


def new(kind, name, fields=None, like=None):
    return {"kind": kind, "name": name, "fields": fields or {}, "like": like}


def change(r, changes, **more):
    ok(page(r).post("/api/settings", json={"changes": changes} | more))


def remove(r, kind, name):
    ok(page(r).post("/api/settings/remove", json={"kind": kind, "name": name}))


# Create, copy, change, remove. Each counts without a restart, and after one.


@both
def test_a_role_and_a_workflow_from_beginning_to_end(board, restarted):
    def used():
        return (restart(board) if restarted else board).project

    answer = create(board, "role", "careful-ui", ROLE | {"instructions": LONG, "talks": True})
    assert answer["address"] == "/settings/role?name=careful-ui"
    task = used().tasks["careful-ui"]
    assert (task.instructions, task.mode, task.talks) == (LONG.strip(), "approval-required", True)
    create(board, "workflow", "ui", {"steps": ["careful-ui", "implement", "review"], "reviews": 3})
    flow = used().workflows["ui"]
    assert (flow.steps, flow.reviews) == (("careful-ui", "implement", "review"), 3)
    assert not differing(TASKS, text_of(board))[0]  # Every other line is as it was.

    create(board, "role", "look", {"instructions": "Look."}, like="review")
    create(board, "workflow", "ui-2", {}, like="ui")
    assert used().tasks["look"].returns_to == "implement"
    assert used().workflows["ui-2"] == flow

    before = text_of(board)
    change(board, {"tasks.look.instructions": "Look: twice.", "tasks.look.comments": False})
    assert (used().tasks["look"].instructions, used().tasks["look"].comments) == (
        "Look: twice.",
        False,
    )
    assert len(differing(before, text_of(board))[0]) == 1
    change(board, {"workflows.ui-2.steps": ["implement", "look", "implement"]})
    change(board, {"workflows.ui-2.then": "ui"})
    flow = used().workflows["ui-2"]
    assert (flow.steps, flow.then) == (("implement", "look", "implement"), "ui")

    for kind, name in (("workflow", "ui-2"), ("workflow", "ui"), ("role", "look")):
        remove(board, kind, name)
    remove(board, "role", "careful-ui")
    assert "look" not in used().tasks and "ui" not in used().workflows
    assert text_of(board) == TASKS
    assert restart(board).project == load_project(board.configured.source)


def test_a_copy_keeps_the_skills_and_leaves_the_original(board):
    (board.main / "ui.md").write_text("Look at the UI.")
    edit(board, "instructions: Review it.}", "skills: [ui.md], instructions: Review it.}")
    board.configured = load_project(board.configured.source)
    create(board, "role", "review-2", {}, like="review")
    one, two = (board.project.tasks[x] for x in ("review", "review-2"))
    assert replace(two, name="review") == one and len(two.skills) == 1


def test_a_field_that_goes_back_to_its_default_needs_no_line(board):
    create(board, "role", "ui", ROLE | {"comments": True, "waits": False, "mode": None})
    assert "comments" not in text_of(board).partition("  ui:")[2]
    change(board, {"tasks.ui.comments": False})
    change(board, {"tasks.ui.model": "gpt-6"})
    change(board, {"tasks.ui.model": None})
    assert "    comments: false\n" in text_of(board) and "gpt-6" not in text_of(board)


def test_a_role_only_in_the_file_is_kept_and_its_name_is_taken(board):
    edit(board, "workflows:\n", "  mine: {provider: codex, instructions: Mine.}\nworkflows:\n")
    assert "there's a role mine already" in no(board, NEW, new("role", "Mine", ROLE))
    create(board, "role", "ui", ROLE)
    assert "mine" in text_of(board) and "mine" not in board.project.tasks
    assert "in use from t3rig's next start: mine." in unescape(page(board).get("/settings").text)


# What's refused, with nothing saved.


BREAKS = [
    *(("role", x, ROLE, "use letters, digits") for x in ("", "a/b", "a\nb")),
    ("role", "Implement", ROLE, "there's a role implement already"),
    ("workflow", "change", {"steps": ["plan"]}, "there's a workflow change already"),
    ("role", "ui", {"provider": "codex"}, "instructions must be a non-empty string"),
    ("role", "ui", {"instructions": "x"}, "provider must be a non-empty string"),
    ("role", "ui", ROLE | {"effort": "high"}, "effort needs a model"),
    ("role", "ui", ROLE | {"returns_to": "ui"}, "returns_to must name another task"),
    ("role", "ui", ROLE | {"skills": ["x"]}, "only in tasks.yaml"),
    ("workflow", "ui", {}, "steps must list known tasks"),
    ("workflow", "ui", {"steps": []}, "steps must list known tasks"),
    ("workflow", "ui", {"steps": ["gone"]}, "there's no gone"),
    ("workflow", "ui", {"steps": ["review"], "reviews": 0}, "all of its steps are checks"),
    ("workflow", "ui", {"steps": ["review", "implement"]}, "which isn't an earlier step"),
    ("workflow", "ui", {"steps": ["plan"], "then": "ui"}, "then must name another workflow"),
]


def test_a_new_one_that_breaks_a_rule_is_refused(board):
    for kind, name, fields, why in BREAKS:
        assert why in no(board, NEW, new(kind, name, fields)), (kind, name, fields)
    assert not board.board.tags


CHANGES = [
    ({"workflows.change.steps": []}, "workflows.change.steps", "at least one"),
    (
        {"workflows.change.steps": ["review"], "workflows.change.reviews": 0},
        "workflows.change.reviews",
        "all of its steps are checks",
    ),
    ({"tasks.plan.effort": "high"}, "tasks.plan.effort", "effort needs a model"),
    ({"tasks.plan.instructions": ""}, "tasks.plan.instructions", "non-empty"),
    ({"max_parallel": 0}, None, "positive integer"),
]


def test_a_change_that_breaks_a_rule_names_its_field(board):
    for changes, field, why in CHANGES:
        assert why in no(board, "/api/settings", {"changes": changes}), changes
        answer = page(board).post("/api/settings", json={"changes": changes})
        assert answer.json().get("field") == field, changes


UNFIXABLE = [
    ({"workflows.change.steps": ["review", "implement"]}, "workflows.change.steps", "earlier"),
    ({"tasks.review.returns_to": "plan"}, "tasks.review.returns_to", "change: the check review"),
    ({"tasks.plan.returns_to": "implement"}, "tasks.plan.returns_to", "plan: the check plan"),
]


def test_a_check_whose_findings_nobody_could_fix_needs_a_yes_in_the_diagram(board):
    """Anywhere else it's refused."""
    for changes, field, why in UNFIXABLE:
        answer = page(board).post("/api/settings", json={"changes": changes})
        assert (answer.status_code, answer.json()["field"]) == (400, field), changes
        assert why in no(board, "/api/settings", {"changes": changes})
        assert why in agree(board, "/api/settings", {"changes": changes, "diagram": True})
        ok(page(board).post("/api/settings/back", json={"setting": field}))


def test_an_old_fault_in_the_file_doesnt_stop_other_changes(board, capsys):
    """A check that returns to no earlier step was never refused in the file, and isn't now."""
    path = board.configured.source
    path.write_text(TASKS + "  odd: {steps: [review, implement]}\n")
    board.configured = load_project(path)
    change(board, {"max_parallel": 2, "tasks.review.model": "gpt-6"})
    change(board, {"workflows.odd.reviews": 3})
    why = "odd: the check review returns to implement, which isn't an earlier step"
    for address in ("/settings", "/settings/workflow?name=odd"):
        assert why in unescape(page(board).get(address).text)
    body = {"changes": {"workflows.odd.steps": ["review"]}}
    assert why in no(board, "/api/settings", body)
    main(["check", str(path)])
    assert why in capsys.readouterr().err
    change(board, {"workflows.odd.steps": ["implement", "review"]})


def test_what_someone_else_changed_meanwhile_is_never_overwritten(board):
    edit(board, "Build it.", "Build it well.")
    seen = {"tasks.implement.instructions": "Build it."}
    wanted = {"tasks.implement.instructions": "Build it my way."}
    answer = page(board).post("/api/settings", json={"changes": wanted, "seen": seen})
    assert answer.status_code == 400 and answer.json()["now"] == "Build it well."
    assert answer.json()["field"] == "tasks.implement.instructions"
    assert "changed meanwhile" in answer.json()["detail"] and "Build it well." in text_of(board)
    page_text = page(board).get("/settings/role?name=plan").text
    version = re.search(r'data-version="(\w+)"', page_text)[1]
    change(board, {"tasks.plan.model": "gpt-6"})
    remove(board, "workflow", "plan")
    body = {"kind": "role", "name": "plan", "version": version}
    assert "changed meanwhile" in no(board, "/api/settings/remove", body)


# Removing what's still used: it asks once, and then takes it out everywhere.


def removed(r, kind, name):
    return agree(r, "/api/settings/remove", {"kind": kind, "name": name})


def test_a_role_goes_from_everything_that_names_it(board):
    create(board, "role", "paper", ROLE)
    create(board, "workflow", "small", {"steps": ["implement"]})
    create(board, "workflow", "spec", {"steps": ["plan"], "then": "small"})
    said = removed(board, "role", "implement")
    assert "The role review sends work back to it, and won't be a check" in said
    assert "The workflow change loses this step" in said
    assert "The workflow small has no other step, so it's removed too" in said
    assert "Nothing follows the workflow spec any more, instead of small" in said
    for project in (board.project, load_project(board.configured.source)):
        assert "implement" not in project.tasks and "small" not in project.workflows
        assert project.tasks["review"].returns_to is None
        assert project.workflows["change"].steps == ("ready-check", "review")
        assert project.workflows["spec"].then is None and not project.faults()
    assert "daily paper" in removed(board, "role", "paper")
    assert "isn't in tasks.yaml any more" in no(
        board, "/api/settings/remove", {"kind": "role", "name": "gone"}
    )


def test_a_removed_role_and_all_that_went_with_it_come_back(board):
    before = settings.settings(load_project(board.configured.source))
    removed(board, "role", "implement")
    client = page(board)
    for kind, name in settings.view(board)["changes"]["removed"]:
        kind = settings.KINDS[kind]
        ok(client.post("/api/settings/restore", json={"kind": kind, "name": name}))
    for field in settings.view(board)["changes"]["fields"]:
        body = {"setting": field["name"]}
        if (answer := client.post("/api/settings/back", json=body)).status_code == 409:
            body["agreed"] = answer.json()["agreed"]  # The check is back before its step is.
            answer = client.post("/api/settings/back", json=body)
        ok(answer)
    now = load_project(board.configured.source)
    assert settings.settings(now) == before == settings.settings(board.project)


def test_one_that_was_brought_back_can_be_removed_again(board):
    """What's in use has it last then, and the file where it was. That isn't a change by hand."""
    change(board, {"workflows.plan.steps": ["plan", "implement"]})
    removed(board, "workflow", "change")
    ok(page(board).post("/api/settings/restore", json={"kind": "workflow", "name": "change"}))
    said = removed(board, "role", "implement")
    assert "workflow change loses" in said and "workflow plan loses" in said


def test_the_workflow_of_cards_without_a_tag_can_go(board):
    create(board, "workflow", "spec", {"steps": ["plan"], "then": "change"})
    said = removed(board, "workflow", "change")
    assert "Cards without a tag have no workflow" in said and "workflow spec" in said
    again = restart(board).project
    assert again.default is None and again.workflows["spec"].then is None


def test_a_workflow_left_with_only_checks_lets_them_run(board):
    """With 0 reviews nothing would run at all, so it wouldn't load."""
    create(board, "workflow", "ui", {"steps": ["plan", "implement", "review"], "reviews": 0})
    create(board, "role", "look", ROLE | {"returns_to": "plan"})
    body = {"changes": {"workflows.ui.steps": ["implement", "look"]}, "diagram": True}
    agree(board, "/api/settings", body)
    said = removed(board, "role", "implement")
    assert "Only checks are left in the workflow ui, so they run again" in said
    flow = restart(board).project.workflows["ui"]
    assert (flow.steps, flow.reviews) == (("look",), 1)


def test_everything_that_goes_with_a_role_is_listed(board):
    """Also the cards of a workflow that goes with it."""
    create(board, "role", "ui", ROLE)
    create(board, "workflow", "ui", {"steps": ["ui"]})
    board.board.rows["8"] = Card("8", "T", "", "url", frozenset({"workflow::ui"}), None)
    board.board.rows["9"] = Card("9", "T", "", "url", frozenset({"task::ui"}), "blocked")
    board.cards = {card.id: card for card in board.board.cards()}
    said = removed(board, "role", "ui")
    assert "The workflow ui has no other step" in said
    assert "Open with the tag task::ui or workflow::ui, and will stop until they get" in said
    assert "another: #8, #9" in said


def test_nothing_is_removed_if_saving_fails(board, monkeypatch):
    def broken(*_):
        raise TaskError("tasks.yaml can't be written: the disk is full")

    body = {"kind": "role", "name": "implement"}
    agreed = page(board).post("/api/settings/remove", json=body).json()["agreed"]
    with monkeypatch.context() as patch:
        patch.setattr(settings.tasks_file, "replace", broken)
        assert "disk is full" in no(board, "/api/settings/remove", body | {"agreed": agreed})
    # The file has changed since the page asked, so it asks again, though in the same words.
    asked = no(board, "/api/settings/remove", body, status=409)
    change(board, {"workflows.change.steps": ["implement", "review", "plan"]})
    assert no(board, "/api/settings/remove", body | {"agreed": agreed}, status=409) == asked


def test_the_only_role_stays(board):
    for name in ("review", "ready-check", "plan"):
        removed(board, "role", name)
    body = {"kind": "role", "name": "implement"}
    assert "the only role" in no(board, "/api/settings/remove", body)


def test_what_names_it_was_changed_by_hand(board):
    edit(board, "plan: {steps: [plan]}", "plan: {steps: [plan, implement]}")
    body = {"kind": "role", "name": "implement"}
    assert "by hand" in no(board, "/api/settings/remove", body)


def test_nothing_is_removed_before_the_board_is_read(rig):  # noqa: F811
    body = {"kind": "workflow", "name": "plan"}
    assert "hasn't read the board yet" in no(rig, "/api/settings/remove", body)


def test_a_card_from_an_older_t3rig_goes_on_without_its_workflow(rig):  # noqa: F811
    rig.tick()
    (run,) = rig.runs.values()
    for key in ("returns", "waits", "follows", "reviews"):
        del run[key]
    rig.complete()  # As the first poll does before anything can be removed.
    removed(rig, "workflow", "change")
    assert rig.flow(run).steps == ("ready-check", "implement", "review")


def test_two_workflows_that_follow_each_other_come_back_together(board):
    edit(
        board,
        "  plan: {steps: [plan]}",
        "  plan: {steps: [plan], then: next}\n  next: {steps: [plan], then: plan}",
    )
    git(board.main, "commit", "-qam", "Two that follow each other")
    board.configured = load_project(board.configured.source)
    before = text_of(board)
    removed(board, "role", "plan")
    ok(page(board).post("/api/settings/restore", json={"kind": "role", "name": "plan"}))
    ok(page(board).post("/api/settings/restore", json={"kind": "workflow", "name": "next"}))
    assert text_of(board) == before and "plan" in board.project.workflows


@pytest.mark.parametrize("state", [None, "blocked"])
def test_removing_names_the_open_cards_with_its_tag(board, state):
    board.board.rows["7"] = Card("7", "T", "", "url", frozenset({"workflow::plan"}), "done")
    board.board.rows["8"] = Card("8", "T", "", "url", frozenset({"task::ui"}), state)
    create(board, "role", "ui", ROLE)
    board.cards = {card.id: card for card in board.board.cards()}
    said = removed(board, "role", "ui")
    assert "Open with the tag task::ui, and will stop until they get another: #8" in said
    remove(board, "workflow", "plan")  # Its only card is in Done.


def test_a_card_at_work_goes_on_until_it_needs_what_was_removed(rig):  # noqa: F811
    rig.tick()
    create(rig, "workflow", "ui", {"steps": ["implement", "review"]})
    rig.board.rows["2"] = Card("2", "T", "", "url", frozenset({"workflow::ui"}), "ready")
    worktree(rig, "2")
    change(rig, {"max_parallel": 3})
    rig.tick()
    assert states(rig)["2"] == "running"
    assert "At work, and go on with the steps they started with: #2" in removed(
        rig, "workflow", "ui"
    )
    assert "will stop in Needs answer if they still need it" in removed(rig, "role", "review")
    reply(rig, "Built.\nT3RIG DONE", "2")
    assert [x["result"] for x in rig.history.read(cards=["2"])] == ["done"]  # Its builder's work.
    rig.tick()
    assert states(rig)["2"] == "blocked"
    assert "the role review is gone from tasks.yaml" in rig.board.notes["2"][-1]


def test_the_last_workflow_can_go_and_a_new_one_come(board):
    path = board.configured.source
    text = "".join(x for x in TASKS.splitlines(True) if "default_workflow" not in x)
    path.write_text(text)
    board.configured = load_project(path)
    remove(board, "workflow", "change")
    remove(board, "workflow", "plan")
    assert "workflows" not in text_of(board)
    assert page(board).get("/settings").status_code == 200
    create(board, "workflow", "on", {"steps": ["implement"]})
    assert restart(board).project.workflows["on"].steps == ("implement",)


# A changed workflow and cards at work.


def finish_review(r, card="1"):
    reply(r, "Looks right.\nT3RIG DONE", card)


OLD = [("ready-check", "done"), ("implement", "done"), ("review", "done")]


def ran(r, card="1"):
    return [(x["task"], x["result"]) for x in r.history.read(cards=[card])]


@pytest.mark.parametrize(
    ("when", "by_page"), [("first step", True), ("review", False), ("approve", True)]
)
def test_a_card_finishes_with_the_steps_it_started_with(rig, when, by_page):  # noqa: F811
    def shorter(r):
        if by_page:
            change(r, {"workflows.change.steps": ["implement"]})
            return r
        edit(r, "steps: [ready-check, implement, review]", "steps: [implement]")
        return restart(r)

    rig.tick()
    if when == "first step":
        rig = shorter(rig)
    path = reviewing(rig)
    if when == "review":
        rig = shorter(rig)
        rig.main = path.parent / "main"
    finish_review(rig)
    if when == "approve":
        rig = shorter(rig)
    rig.tick()
    assert states(rig) == {"1": "approve"} and ran(rig) == OLD
    rig.board.requests["issue-1"] = replace(rig.board.requests["issue-1"], conflict=True)
    rig.tick()  # Back to the same builder.
    assert states(rig) == {"1": "running"} and rig.runs["1"]["step"] == 1
    push_fix(rig)
    reply(rig, "Fixed.\nT3RIG DONE")
    change(rig, {"max_parallel": 2})
    rig.board.rows["2"] = Card("2", "T", "", "url", frozenset(), "ready")
    worktree(rig, "2")
    rig.tick()
    assert rig.runs["2"]["steps"] == ["implement"]


def test_a_changed_role_counts_from_the_next_step(rig):  # noqa: F811
    """The step at work ends as it began, here with questions."""
    worktree(rig)
    rig.tick()
    change(rig, {"tasks.ready-check.talks": False, "tasks.implement.instructions": "Build: now."})
    reply(rig, "1. Which color?")
    assert states(rig) == {"1": "blocked"}
    rig.board.rows["1"] = replace(rig.board.rows["1"], state="ready")
    rig.tick()
    rig.t3.say(rig.runs["1"]["thread"], "Fine.\nT3RIG DONE")
    rig.t3.put("t", threadId=rig.runs["1"]["thread"], status="completed")
    rig.tick()
    rig.tick()
    assert "Build: now." in [text for thread, text in rig.t3.sent if thread != "lead"][-1]


@pytest.mark.parametrize("target", ["ready-check", "plan"])
def test_findings_of_a_check_whose_target_was_changed(rig, target):  # noqa: F811
    """They go to the new one if that's among the card's steps, or else to the nearest builder."""
    create(rig, "workflow", "other", {"steps": ["plan", "implement"]})
    change(rig, {"workflows.change.reviews": 1})
    worktree(rig)
    reply(rig, "Fine.\nT3RIG DONE")
    change(rig, {"default_workflow": "other"})
    if target == "plan":
        change(
            rig,
            {
                "tasks.review.returns_to": "plan",
                "workflows.change.steps": ["ready-check", "plan", "implement", "review"],
            },
        )
    else:
        change(rig, {"tasks.review.returns_to": "ready-check"})
    path = rig.main.parent / "wt-1"
    (path / "new.txt").write_text("new")
    git(path, "add", ".")
    git(path, "commit", "-qm", "new")
    reply(rig, "Built.\nT3RIG DONE")
    rig.tick()
    said = [text for thread, text in rig.t3.sent if thread != "lead"][-1]
    back = target if target == "ready-check" else "implement"
    assert f"T3RIG CHANGES (send it back to {back} with your findings)" in said
    reply(rig, "It breaks.\nT3RIG CHANGES")
    assert rig.runs["1"]["steps"][rig.runs["1"]["step"]] == back


def test_a_card_keeps_its_builder_when_a_step_can_wait_no_more(rig):  # noqa: F811
    """Without a check, the builder is the first step that can't wait for other cards."""
    create(rig, "workflow", "plain", {"steps": ["ready-check", "implement"]})
    change(rig, {"tasks.ready-check.waits": True, "default_workflow": "plain"})
    worktree(rig)
    rig.tick()
    change(rig, {"tasks.ready-check.waits": False})
    r = restart(rig)
    assert r.project.builder(r.project.workflows["plain"]) == 0  # For the next card.
    assert r.project.builder(r.flow(r.runs["1"])) == 1


def test_the_last_number_of_reviews_stays_if_the_workflow_is_gone(rig):  # noqa: F811
    change(rig, {"workflows.change.reviews": 1})
    reviewing(rig)
    change(rig, {"workflows.change.reviews": 3})
    rig.tick()
    edit(rig, "  change: {steps: [ready-check, implement, review], reviews: 3}\n", "")
    edit(rig, "default_workflow: change\n", "")
    r = restart(rig)
    reply(r, "It breaks.\nT3RIG CHANGES")
    assert states(r) == {"1": "running"}
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    assert states(r) == {"1": "review"}  # It may look again.


def test_a_role_that_a_card_needs_and_thats_gone_stops_the_card(rig):  # noqa: F811
    worktree(rig)
    rig.tick()
    text = text_of(rig)
    text = re.sub(r"(?m)^  review: .*\n", "", text)
    rig.configured.source.write_text(text.replace(", review]", "]"))
    r = restart(rig)
    r.main = rig.main
    reply(r, "Fine.\nT3RIG DONE")
    reply(r, "Built.\nT3RIG DONE")
    r.tick()
    assert states(r) == {"1": "blocked"}
    assert "the role review is gone from tasks.yaml" in r.board.notes["1"][-1]
    assert "a role that it needs is gone" in to_lead(r)[-1]


def test_a_run_from_an_older_t3rig_takes_what_it_lacks_from_the_workflow_now(rig):  # noqa: F811
    worktree(rig)
    rig.tick()
    kept = ("follows", "reviews", "returns", "untagged", "role")
    for key in kept:
        del rig.runs["1"][key]
    rig.save()
    rig.t3.put("t", threadId=rig.runs["1"]["thread"], status="running")
    r = restart(rig)
    r.tick()
    assert r.runs["1"]["reviews"] == 2 and r.runs["1"]["returns"]["review"] == "implement"
    change(r, {"workflows.change.steps": ["implement"]})
    reply(r, "Fine.\nT3RIG DONE")
    assert states(r) == {"1": "running"}


def test_a_finished_spec_waits_for_its_yes_after_its_workflow_changed(rig):  # noqa: F811
    create(rig, "workflow", "spec", {"steps": ["ready-check"], "then": "change"})
    rig.board.rows["1"] = replace(rig.board.rows["1"], labels=frozenset({"workflow::spec"}))
    worktree(rig)
    reply(rig, "The spec.\nT3RIG DONE")
    assert states(rig) == {"1": "blocked"}
    change(rig, {"workflows.spec.then": None})
    server = BoardServer(rig, 30)
    client = TestClient(create_app(server), base_url="http://127.0.0.1", headers=CHANGE)
    (card,) = [c for column in client.get("/api/board").json()["columns"] for c in column["cards"]]
    assert card["stop"]["kind"] == "spec"


# What a role may do.


LEVELS = ("approval-required", "auto-accept-edits", "auto", "full-access")


def sign_in(credential, access):
    record = json.loads(credential.read_text())
    credential.write_text(json.dumps(record | {"access": access}))


def test_a_mode_goes_up_to_the_level_of_the_sign_in(board, credential):
    sign_in(credential, "auto-accept-edits")
    change(board, {"tasks.implement.mode": "auto-accept-edits"})
    why = no(board, "/api/settings", {"changes": {"tasks.implement.mode": "auto"}})
    assert "more than the T3 sign-in allows" in why and "t3rig login --access auto`" in why
    assert "login --access full-access" in no(
        board, NEW, new("role", "x", ROLE | {"mode": LEVELS[3]})
    )
    sign_in(credential, None)
    why = no(board, "/api/settings", {"changes": {"tasks.plan.mode": "auto-accept-edits"}})
    assert "isn't known" in why and "t3rig login --access" in why
    change(board, {"tasks.implement.mode": "approval-required"})  # Less is always fine.


def test_a_mode_thats_above_the_level_already_stops_only_its_copy(board, credential):
    edit(board, "implement: {provider: codex", "implement: {provider: codex, mode: full-access")
    board.configured = load_project(board.configured.source)
    change(board, {"tasks.implement.model": "gpt-6", "max_parallel": 2})
    assert "more than the T3 sign-in" in no(board, NEW, new("role", "x", {}, like="implement"))
    create(board, "role", "x", {"mode": "auto"}, like="implement")


@pytest.fixture
def paired(board):
    """A paired phone, for a project where git and the file have modes above the lowest."""
    text = TASKS.replace("plan: {provider: codex", "plan: {provider: codex, mode: auto")
    text = text.replace(
        "workflows:\n", "  extra: {provider: codex, mode: auto, instructions: X.}\nworkflows:\n"
    )
    board.configured.source.write_text(text)
    git(board.main, "commit", "-qam", "modes")
    board.configured = load_project(board.configured.source)
    phone = Paired(board).paired()
    phone.headers.update(CHANGE)
    return SimpleNamespace(rig=board, phone=phone)


def test_a_paired_device_cant_allow_a_role_more_in_any_way(paired):
    r, phone = paired.rig, paired.phone
    ok(phone.post("/api/settings", json={"changes": {"tasks.plan.mode": "auto-accept-edits"}}))
    remove(r, "role", "extra")
    edit(r, "review: {provider: codex", "review: {provider: codex, mode: auto")  # By hand.
    ways = [
        ("/api/settings", {"changes": {"tasks.implement.mode": "auto"}}),
        (NEW, new("role", "x", ROLE | {"mode": "auto"})),
        (NEW, new("role", "x", {"mode": "auto"}, like="plan")),
        ("/api/settings/back", {"setting": "tasks.plan.mode"}),
        ("/api/settings/restore", {"kind": "role", "name": "extra"}),
        (
            "/api/settings",
            {"changes": {"tasks.review.mode": "auto"}, "seen": {"tasks.review.mode": "auto"}},
        ),
    ]
    for address, body in ways:
        why = no(r, address, body, phone)
        assert "not from a paired device" in why, body
    shown = phone.get("/settings/role?name=implement").text
    assert re.search(r'value="auto"[^>]*disabled', shown)
    ok(phone.post(NEW, json=new("role", "same", {}, like="plan")))  # As much as the original.
    assert r.project.tasks["same"].mode == "auto-accept-edits"
    for address, body in ways:  # The computer itself may.
        ok(page(r).post(address, json=body | ({"name": "y"} if body.get("like") else {})))


def test_raising_a_mode_asks_and_says_what_it_allows(board):
    shown = unescape(page(board).get("/settings/role?name=implement").text)
    option = re.search(r'<option value="auto"[^>]*>', shown)[0]
    assert "implement may then do more" in option and "T3's own checks" in option
    assert "data-ask" not in re.search(r'<option value="approval-required"[^>]*>', shown)[0]


def test_without_the_pages_header_nothing_is_changed(board):
    client = page(board, headers={})
    for address in (
        *("/api/settings", "/api/settings/back", NEW, "/api/settings/remove"),
        *("/api/settings/restore", "/api/settings/tags", "/api/settings/tags/create"),
    ):
        assert client.post(address, json={}).status_code == 403


# Tags.


def test_a_new_one_gets_its_tag(board):
    create(board, "role", "ui", ROLE)
    create(board, "workflow", "ui", {"steps": ["ui"]})
    assert board.board.tags.keys() == {"task::ui", "workflow::ui"}


def test_a_tag_that_cant_be_created_loses_nothing(board):
    server = BoardServer(board, 30)
    client = TestClient(create_app(server), base_url="http://127.0.0.1", headers=CHANGE)
    board.board.fail = True
    ok(client.post(NEW, json=new("workflow", "ui", {"steps": ["implement"]})))
    assert "ui" in restart(board).project.workflows
    shown = unescape(client.get("/settings/workflow?name=ui").text)
    assert "couldn't be created in GitLab: offline" in shown and "data-create-tag" in shown
    assert client.post("/api/settings/tags/create", json={"tag": "workflow::ui"}).status_code == 502
    board.board.fail = False
    ok(client.post("/api/settings/tags/create", json={"tag": "workflow::ui"}))
    assert "workflow::ui" in board.board.tags
    assert "couldn't be created" not in client.get("/settings/workflow?name=ui").text
    assert client.post("/api/settings/tags/create", json={"tag": "other"}).status_code == 400


def test_the_page_of_the_tags(board):
    for name in ("workflow::change", "task::old", "Ready"):
        board.board.create_label(name)
    board.board.rows["7"] = Card("7", "T", "", "url", frozenset({"workflow::change"}), None)
    board.tick()
    client = page(board)
    ok(
        client.post(
            "/api/settings/tags",
            json={"tag": "workflow::change", "color": "#1F75CB", "description": " Usual. "},
        )
    )
    shown = unescape(client.get("/settings/tags/list").text)
    used, _, unused = shown.partition("Not used any more")
    assert "ready-check → implement → review*" in used and "1 open card" in used
    assert 'value="#1f75cb"' in used and 'value="Usual."' in used
    assert "Missing in GitLab" in used and 'data-create-tag="workflow::plan"' in used
    assert "task::old" in unused and "Ready" not in shown
    bad = {"tag": "workflow::change", "color": "red", "description": ""}
    assert client.post("/api/settings/tags", json=bad).json()["field"] == "color"
    assert client.post("/api/settings/tags", json=bad | {"tag": "Ready"}).status_code == 400
    board.board.fail = True
    assert "can't be read from GitLab: offline" in unescape(client.get("/settings/tags/list").text)


# What isn't in git yet.


def test_each_change_is_listed_and_goes_back(board):
    create(board, "role", "ui", ROLE)
    remove(board, "workflow", "plan")
    change(board, {"tasks.implement.instructions": LONG, "workflows.change.steps": ["implement"]})
    client = page(board)
    assert "Not in git yet (4) >" in unescape(client.get("/settings").text)
    shown = unescape(client.get("/settings/changes").text)
    assert "Now implement. In git: ready-check → implement → review" in shown
    assert "removed workflow" in shown and "new role" in shown and "# Not a comment" in shown
    for name in ("tasks.implement.instructions", "workflows.change.steps"):
        ok(client.post("/api/settings/back", json={"setting": name}))
    ok(client.post("/api/settings/restore", json={"kind": "workflow", "name": "plan"}))
    remove(board, "role", "ui")
    text = text_of(board)
    assert load_project(board.configured.source).workflows["change"].reviews == 2
    change(board, {"workflows.change.reviews": 2})
    assert text == TASKS.replace("review]}", "review], reviews: 2}")
    assert "Not in git yet (" not in client.get("/settings").text


def test_the_reviews_of_a_workflow_that_has_checks_only_here_are_listed_and_go_back(board):
    client, reviews = page(board), "workflows.plan.reviews"
    before = {"workflows.plan.steps": ["plan", "implement", "review"], reviews: 0}

    def listed():
        shown = client.get("/settings/changes").text
        return {x for x in before if f'data-back="{x}"' in shown}

    change(board, before)
    assert listed() == before.keys()
    assert "Now 0. In git: 2" in unescape(client.get("/settings/changes").text)
    ok(client.post("/api/settings/back", json={"setting": "workflows.plan.steps"}))
    assert text_of(board) == TASKS and not listed()  # As the number came with the steps.

    change(board, before)
    ok(client.post("/api/settings/back", json={"setting": reviews}))
    assert listed() == {"workflows.plan.steps"} and board.project.workflows["plan"].reviews == 2

    # Taking the check out by hand on the page leaves the number, so it's still listed.
    change(board, {reviews: 0})
    change(board, {"workflows.plan.steps": ["plan"]})
    assert listed() == {reviews}
    ok(client.post("/api/settings/back", json={"setting": reviews}))
    assert text_of(board) == TASKS and not listed()


def test_going_back_is_refused_if_it_would_break_something(board):
    git(board.main, "commit", "-q", "--allow-empty", "-m", "same")
    remove(board, "workflow", "plan")
    remove(board, "role", "plan")
    body = {"kind": "workflow", "name": "plan"}
    assert "there's no plan" in no(board, "/api/settings/restore", body)
    ok(page(board).post("/api/settings/restore", json=body | {"kind": "role"}))
    ok(page(board).post("/api/settings/restore", json=body))
    assert text_of(board) == TASKS
    gone = {"kind": "role", "name": "gone"}
    assert "no role gone" in no(board, "/api/settings/restore", gone)


def test_a_role_named_like_a_setting_isnt_mistaken_for_one(board):
    create(board, "role", "a", ROLE | {"model": "gpt-6"})
    git(board.main, "commit", "-qam", "a")
    create(board, "role", "a.model", ROLE)
    remove(board, "role", "a")
    shown = unescape(page(board).get("/settings/changes").text)
    assert 'a.model</a></b> <span class="fact">new role' in shown and "removed role" in shown
    ok(page(board).post("/api/settings/restore", json={"kind": "role", "name": "a"}))
    assert board.project.tasks["a"].model == "gpt-6" and "a.model" in board.project.tasks


# The pages.


def test_every_page_opens(board):
    create(board, "role", "a.model", ROLE | {"instructions": "</textarea><b>&"})
    client = page(board)
    for address in (
        *("/settings", "/settings/changes", "/settings/tags", "/settings/role/new"),
        *("/settings/workflow/new", "/settings/role/new?copy=plan"),
        *("/settings/workflow/new?copy=change", "/settings/workflow?name=change"),
        *(f"/settings/role?name={name}" for name in board.project.tasks),
    ):
        answer = client.get(address)
        assert answer.status_code == 200, address
        assert "</textarea><b>" not in answer.text
    for address in ("/settings/role?name=gone", "/settings/workflow/new?copy=gone"):
        assert client.get(address).status_code == 404


def test_the_overview_shows_steps_checks_and_what_follows(board):
    create(board, "workflow", "spec", {"steps": ["ready-check"], "then": "change"})
    shown = unescape(page(board).get("/settings").text)
    assert "ready-check → implement → review*" in shown
    assert "ready-check => your yes, then change" in shown and "not in git yet" in shown
