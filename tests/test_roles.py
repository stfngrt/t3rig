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

from t3rig.boards import Card
from t3rig.cli import main
from t3rig.page import BoardServer, create_app
from t3rig.project import load_project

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


def no(r, address, body, client=None):
    """It's refused, and nothing is saved. Returns the reason."""
    before, used = text_of(r), r.project
    answer = (client or page(r)).post(address, json=body)
    assert answer.status_code == 400, answer.text
    assert (text_of(r), r.project) == (before, used)
    return answer.json()["detail"]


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


@pytest.mark.parametrize(
    ("kind", "name", "fields", "why"),
    [
        *(("role", x, ROLE, "use letters, digits") for x in ("", "a b", "a/b", "ü!", "a\nb")),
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
    ],
)
def test_a_new_one_that_breaks_a_rule_is_refused(board, kind, name, fields, why):
    assert why in no(board, NEW, new(kind, name, fields))
    assert not board.board.tags


@pytest.mark.parametrize(
    ("changes", "field", "why"),
    [
        ({"workflows.change.steps": []}, "workflows.change.steps", "at least one"),
        ({"workflows.change.steps": ["review", "implement"]}, "workflows.change.steps", "earlier"),
        (
            {"workflows.change.steps": ["review"], "workflows.change.reviews": 0},
            "workflows.change.reviews",
            "all of its steps are checks",
        ),
        (
            {"tasks.review.returns_to": "plan"},
            "tasks.review.returns_to",
            "change: the check review",
        ),
        ({"tasks.plan.returns_to": "implement"}, "tasks.plan.returns_to", "plan: the check plan"),
        ({"tasks.plan.effort": "high"}, "tasks.plan.effort", "effort needs a model"),
        ({"tasks.plan.instructions": ""}, "tasks.plan.instructions", "non-empty"),
        ({"max_parallel": 0}, None, "positive integer"),
    ],
)
def test_a_change_that_breaks_a_rule_names_its_field(board, changes, field, why):
    assert why in no(board, "/api/settings", {"changes": changes})
    answer = page(board).post("/api/settings", json={"changes": changes})
    assert answer.json().get("field") == field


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
    assert why in no(board, "/api/settings", {"changes": {"workflows.odd.steps": ["review"]}})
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


# Removing what's still needed.


def why_kept(r, kind, name):
    return no(r, "/api/settings/remove", {"kind": kind, "name": name})


def test_what_the_file_needs_isnt_removed(board):
    create(board, "role", "paper", ROLE)
    create(board, "workflow", "spec", {"steps": ["ready-check"], "then": "plan"})
    assert "the workflow change has it as a step" in why_kept(board, "role", "ready-check")
    assert "the role review sends work back to it" in why_kept(board, "role", "implement")
    assert "t3rig paper" in why_kept(board, "role", "paper")
    assert "for cards without a tag" in why_kept(board, "workflow", "change")
    assert "the workflow spec is followed by it" in why_kept(board, "workflow", "plan")
    assert "isn't in tasks.yaml any more" in why_kept(board, "role", "gone")


def test_nothing_is_removed_before_the_board_is_read(rig):  # noqa: F811
    assert "hasn't read the board yet" in why_kept(rig, "workflow", "plan")


@pytest.mark.parametrize("state", [None, "ready", "blocked"])
def test_an_open_card_with_its_tag_keeps_it(board, state):
    board.board.rows["7"] = Card("7", "T", "", "url", frozenset({"workflow::plan"}), "done")
    board.board.rows["8"] = Card("8", "T", "", "url", frozenset({"task::ui"}), state)
    create(board, "role", "ui", ROLE)
    board.cards = {card.id: card for card in board.board.cards()}
    assert "card #8 is open and has its tag" in why_kept(board, "role", "ui")
    remove(board, "workflow", "plan")  # Its only card is in Done.


def test_a_card_at_work_keeps_its_role_and_workflow_and_what_follows(rig):  # noqa: F811
    rig.tick()
    create(rig, "workflow", "next", {"steps": ["implement"]})
    create(rig, "role", "ui", ROLE)
    create(rig, "workflow", "ui", {"steps": ["ui", "implement"], "then": "next"})
    rig.board.rows["2"] = Card("2", "T", "", "url", frozenset({"workflow::ui"}), "ready")
    worktree(rig, "2")
    change(rig, {"max_parallel": 3})
    rig.tick()
    assert states(rig)["2"] == "running"
    change(rig, {"workflows.ui.steps": ["implement"], "workflows.ui.then": None})
    for kind, name in (("role", "ui"), ("workflow", "ui"), ("workflow", "next")):
        assert "card #2 is at work with it" in why_kept(rig, kind, name)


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


@pytest.mark.parametrize("by_page", [True, False])
@pytest.mark.parametrize("when", ["first step", "review", "approve"])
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
