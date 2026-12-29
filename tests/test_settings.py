"""The settings changed on the page are written into tasks.yaml, and count from the next decision or
step, without a restart and after one."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from html import unescape

import pytest
from fastapi.testclient import TestClient
from test_merge_requests import (  # noqa: F401
    TASKS,
    build,
    merge,
    push_fix,
    replace_scheduler,
    reply,
    rig,
)
from test_pause import CHANGE
from test_places import SPEC, at_work, note, ready, specs, states, to, worktree  # noqa: F401
from test_rounds import reviewed
from test_scheduler import led, runner, to_lead  # noqa: F401

from t3rig import cli
from t3rig.page import BoardServer, create_app
from t3rig.project import load_project
from t3rig.scheduler import state_file
from t3rig.settings import move, moved_file, settings_file
from t3rig.t3 import T3Error
from t3rig.threads import TaskError


def page(r, headers=CHANGE):
    app = create_app(BoardServer(r, 30))
    return TestClient(app, base_url="http://127.0.0.1", headers=headers)


def change(r, **changes):
    """Change settings as the page does. `__` is a dot."""
    changes = {name.replace("__", "."): value for name, value in changes.items()}
    answer = page(r).post("/api/settings", json={"changes": changes})
    assert answer.status_code == 200, answer.text


def back(r, setting):
    assert page(r).post("/api/settings/back", json={"setting": setting}).status_code == 200


def restart(r):
    """A new t3rig that reads the same tasks.yaml."""
    fresh = replace_scheduler(r)
    fresh.configured = load_project(r.configured.source)
    return fresh


def text_of(r):
    return r.configured.source.read_text()


def running(r):
    return [thread.get("status") for thread in r.t3.threads].count("running")


both = pytest.mark.parametrize("restarted", [False, True])


# Each setting is used without a restart, and after one.


@both
def test_the_number_of_places(rig, restarted):  # noqa: F811
    ready(rig, "2", "3")
    build(rig, "1")
    change(rig, max_parallel=2)
    rig = restart(rig) if restarted else rig
    assert restarted or note(rig, "2") == "Starts next"
    rig.tick()
    assert states(rig) == {"1": "approve", "2": "running", "3": "ready"}
    at_work(rig, "2")
    back(rig, "max_parallel")
    merge(rig, "1")
    rig.tick()
    rig.tick()
    assert states(rig) == {"2": "running", "3": "ready"} and text_of(rig) == TASKS


def test_specs_go_by_the_number_of_places_on_the_page(specs):  # noqa: F811
    build(specs, "1")
    ready(specs, "2", "3", "4", labels=SPEC)
    change(specs, max_parallel=2)
    specs.tick()
    assert states(specs) == {"1": "approve", "2": "running", "3": "running", "4": "ready"}


@both
def test_a_steps_model_and_effort(rig, restarted):  # noqa: F811
    worktree(rig)
    change(rig, tasks__implement__model=" gpt-6 ", tasks__implement__effort="high")
    rig = restart(rig) if restarted else rig
    reply(rig, "Nothing to ask.\nT3RIG DONE")
    rig.tick()
    first, second = rig.t3.launched
    assert "modelSelection" not in first
    assert second["modelSelection"]["model"] == "gpt-6"
    assert "high" in json.dumps(second["modelSelection"]["options"])
    back(rig, "tasks.implement.effort")
    back(rig, "tasks.implement.model")
    assert rig.project == rig.configured


@both
@pytest.mark.parametrize(("reviews", "state"), [(1, "approve"), (2, "review")])
def test_the_review_rounds(rig, restarted, reviews, state):  # noqa: F811
    change(rig, workflows__change__reviews=reviews)
    rig = restart(rig) if restarted else rig
    reviewed(rig)
    push_fix(rig)
    reply(rig, "Fixed.\nT3RIG DONE")
    assert states(rig) == {"1": state}


@both
def test_how_often_the_lead_is_woken(led, restarted):  # noqa: F811
    led.tick()
    led.t3.threads[0]["status"] = "running"
    change(led, wake_lead_minutes=10**15)  # More than Python's times can hold.
    if restarted:
        project = replace(load_project(led.configured.source), parallel=1, worktrees=False)
        moment, led = led.moment, type(led)(project, led.board, led.t3, led.path)
        led.moment, led.clock = moment, lambda: led.moment
    led.tick()
    led.moment += timedelta(minutes=20)
    led.tick()
    assert not to_lead(led)
    change(led, wake_lead_minutes=15)
    led.tick()
    assert "regular wake-up" in to_lead(led)[-1]
    change(led, wake_lead_minutes=None)
    led.moment += timedelta(days=2)
    led.tick()
    assert len(to_lead(led)) == 1 and led.project.wake_lead is None


# The file, when it's changed by hand meanwhile.


def edit(r, old, new):
    text = text_of(r)
    assert old in text
    r.configured.source.write_text(text.replace(old, new))


def refused(r, changes, **more):
    answer = page(r).post("/api/settings", json={"changes": changes} | more)
    assert answer.status_code == 400, answer.text
    return answer.json()["detail"]


def test_another_change_by_hand_is_kept_and_counts_at_the_next_start(rig):  # noqa: F811
    edit(rig, "Build it.", "Build it well.")
    edit(rig, "merge_requests: true", "merge_requests: true  # Mine.\nwake_lead_minutes: 45")
    change(rig, max_parallel=3)
    text = text_of(rig)
    assert "# Mine." in text and "wake_lead_minutes: 45" in text and "max_parallel: 3" in text
    assert (rig.project.parallel, rig.project.wake_lead) == (3, None)
    shown = page(rig).get("/settings").text
    assert "tasks.yaml has another value: 45. That counts from t3rig's next start" in shown
    assert restart(rig).project.wake_lead == 45


def test_a_change_by_hand_of_the_same_setting_is_never_overwritten_unseen(rig):  # noqa: F811
    edit(rig, "max_parallel: 1", "max_parallel: 5")
    for seen in ({}, {"seen": {}}, {"seen": {"max_parallel": 1}}, {"seen": None}):
        why = refused(rig, {"max_parallel": 3}, **seen)
        assert "changed meanwhile: max_parallel is 5 there" in why
    assert "max_parallel: 5" in text_of(rig) and rig.project.parallel == 1
    answer = page(rig).post(  # The page showed the 5.
        "/api/settings", json={"changes": {"max_parallel": 3}, "seen": {"max_parallel": 5}}
    )
    assert answer.status_code == 200
    assert "max_parallel: 3" in text_of(rig) and rig.project.parallel == 3
    edit(rig, "max_parallel: 3", "max_parallel: 5")
    rig.configured.source.touch()
    page(rig).post(
        "/api/settings", json={"changes": {"max_parallel": 5}, "seen": {"max_parallel": 5}}
    )
    assert rig.project.parallel == 5  # Taken into use as it is.


@pytest.mark.parametrize("broken", ["{", "tasks: 1\n", TASKS + "max_parallel: 2\nx: 1\n"])
def test_a_broken_file_is_left_alone_and_the_page_says_so(rig, broken):  # noqa: F811
    rig.configured.source.write_text(broken)
    refused(rig, {"max_parallel": 3})
    assert text_of(rig) == broken and rig.project.parallel == 1
    assert "Nothing can be saved here now." in page(rig).get("/settings").text


def test_a_step_that_was_taken_out_by_hand_cant_be_changed(rig):  # noqa: F811
    edit(rig, "  plan: {provider: codex, waits: true, instructions: Plan it.}\n", "")
    edit(rig, "  plan: {steps: [plan]}\n", "")
    assert "isn't in tasks.yaml any more" in refused(rig, {"tasks.plan.model": "gpt-6"})
    assert "It isn't in tasks.yaml any more" in page(rig).get("/settings").text


@pytest.mark.skipif(os.getuid() == 0, reason="root can write everything")
def test_a_file_that_cant_be_written_changes_nothing(rig):  # noqa: F811
    rig.configured.source.chmod(0o444)
    assert "can't be written" in refused(rig, {"max_parallel": 3})
    assert text_of(rig) == TASKS and rig.project.parallel == 1


def test_a_symbolic_link_stays_one(rig, tmp_path):  # noqa: F811
    real = tmp_path / "real.yaml"
    rig.configured.source.rename(real)
    rig.configured.source.symlink_to(real)
    change(rig, max_parallel=3)
    assert rig.configured.source.is_symlink() and "max_parallel: 3" in real.read_text()


def test_two_saves_at_once_are_both_kept(rig):  # noqa: F811
    client, names = page(rig), [f"tasks.{x}.model" for x in ("implement", "review", "plan")]

    def save(name):
        return client.post("/api/settings", json={"changes": {name: "gpt-6"}}).status_code

    with ThreadPoolExecutor() as pool:
        assert list(pool.map(save, names)) == [200] * 3
    assert text_of(rig).count("model: gpt-6") == 3
    assert [rig.project.tasks[x].model for x in ("implement", "review", "plan")] == ["gpt-6"] * 3


# What an older t3rig kept in a file of its own.

ROUNDS = "workflows.change.max_review_rounds"
REVIEWS = "workflows.change.reviews"


def older(r, changes, extra=""):
    """tasks.yaml with these keys in `change`, and what an older t3rig saved beside its state."""
    path = r.configured.source
    path.write_text(path.read_text().replace("review]}", f"review]{extra}}}"))
    r.configured = load_project(path)
    settings_file(r.path).parent.mkdir(parents=True, exist_ok=True)
    text = changes if isinstance(changes, bytes) else json.dumps(changes).encode()
    settings_file(r.path).write_bytes(text)
    return r


def start(r):
    """What `t3rig run` does first. Returns what it logs."""
    project, unmoved, log = move(load_project(r.configured.source), r.path)
    r.configured, r.unmoved = project, unmoved
    return log


@pytest.mark.parametrize(
    ("extra", "used"),
    [
        ("", 3),
        (", max_review_rounds: 4", 3),
        (", max_review_rounds: 4, check_once: [review]", 1),
        (", reviews: 2", 2),
        (", reviews: 0", 0),
    ],
)
def test_its_changes_are_moved_into_tasks_yaml_once(rig, extra, used):  # noqa: F811
    saved = {ROUNDS: 3, "max_parallel": 2, "tasks.implement.model": "gpt-6"}
    r = older(rig, saved, extra)
    before = r.project
    assert before.parallel == 2  # `t3rig preview` and `t3rig paper` read it, and move nothing.
    log = start(r)
    assert "Written into tasks.yaml: max_parallel is 2, tasks.implement.model is gpt-6" in log[0]
    assert ("doesn't count any more" in " ".join(log)) == (used != 3)
    assert r.project.workflows["change"].reviews == used == before.workflows["change"].reviews
    assert r.project == load_project(r.configured.source)
    assert json.loads(moved_file(r.path).read_text()) == saved
    assert not settings_file(r.path).exists()
    text = text_of(r)
    assert start(r) == [] and text_of(r) == text  # A second start.


def test_a_stop_between_writing_and_renaming_changes_nothing(rig, monkeypatch):  # noqa: F811
    r = older(rig, {"max_parallel": 2})
    with monkeypatch.context() as patch:
        patch.setattr("t3rig.settings.moved_file", lambda state: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            start(r)
    text = text_of(r)
    assert "max_parallel: 2" in text and settings_file(r.path).exists()
    assert start(r) == [] and text_of(r) == text and r.project.parallel == 2


def test_what_doesnt_fit_is_left_out_and_logged(rig):  # noqa: F811
    r = older(
        rig,
        {
            "tasks.gone.model": "gpt-6",
            "tasks.implement.mode": "full-access",
            "tasks.review.effort": "high",
            "max_parallel": "many",
            "wake_lead_minutes": 20,
        },
    )
    log = "\n".join(start(r))
    assert "Left out: tasks.review.effort is high. review: effort needs a model" in log
    assert "Left out: max_parallel is many." in log
    for name in ("tasks.gone.model", "tasks.implement.mode"):
        assert f"it doesn't count any more: {name}" in log
    assert text_of(r) == TASKS.replace(
        "default_workflow: change\n", "default_workflow: change\nwake_lead_minutes: 20\n"
    )
    assert not settings_file(r.path).exists()


@pytest.mark.parametrize("damage", [b"", b"{", b"\xff\xfe", b"[]", b"null", b"3", b"[" * 10**5])
def test_a_damaged_one_is_left_out(rig, damage):  # noqa: F811
    r = older(rig, damage)
    assert r.project == r.configured
    assert "can't be read" in start(r)[0] and text_of(r) == TASKS
    assert moved_file(r.path).read_bytes() == damage


@pytest.mark.skipif(os.getuid() == 0, reason="root can write everything")
def test_they_go_on_counting_if_tasks_yaml_cant_be_written(rig):  # noqa: F811
    r = older(rig, {"max_parallel": 2})
    r.configured.source.chmod(0o444)
    assert "aren't in tasks.yaml yet" in start(r)[0]
    assert r.project.parallel == 2 and settings_file(r.path).exists()
    shown = unescape(page(r).get("/settings").text)
    assert "isn't in tasks.yaml yet, but counts all the same" in shown
    assert "can't be written" in shown and "tasks.yaml has another value: 1." in shown
    assert "can't be written" in refused(r, {"wake_lead_minutes": 5})
    r.configured.source.chmod(0o644)
    change(r, wake_lead_minutes=5)
    assert "max_parallel: 2" in text_of(r) and "wake_lead_minutes: 5" in text_of(r)
    assert (r.project.parallel, r.project.wake_lead) == (2, 5)
    assert not settings_file(r.path).exists()
    assert "isn't in tasks.yaml yet" not in page(r).get("/settings").text


def test_the_command_moves_them_at_its_start(rig, monkeypatch, capsys):  # noqa: F811
    r = older(rig, {"max_parallel": 2})
    r.path = state_file(r.configured)
    settings_file(r.path).parent.mkdir(parents=True, exist_ok=True)
    settings_file(r.path).write_text(json.dumps({"max_parallel": 2}))
    seen = []
    monkeypatch.setattr("t3rig.cli.serve", lambda scheduler, *args: seen.append(scheduler))
    assert cli.main(["run", str(r.configured.source)]) == 0
    assert "Written into tasks.yaml: max_parallel is 2" in capsys.readouterr().out
    assert seen[0].project.parallel == 2 and "max_parallel: 2" in text_of(r)


# What's refused.


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"max_parallel": 0}, "positive integer"),
        ({"max_parallel": "2"}, "positive integer"),
        ({"max_parallel": True}, "positive integer"),
        ({"max_parallel": None}, "positive integer"),
        ({"wake_lead_minutes": 1.5}, "positive integer"),
        *(({"workflows.change.reviews": n}, "0 or more") for n in (-1, 1.5, True, "1", None)),
        ({"tasks.implement.model": " "}, "non-empty string"),
        ({"tasks.implement.effort": "high"}, "effort needs a model"),
        ({"tasks.implement.model": "gpt-6", "max_parallel": 0}, "positive integer"),
        ({"tasks.implement.provider": "x"}, "unsupported provider"),
        ({"tasks.implement.instructions": " "}, "non-empty string"),
        ({"tasks.implement.talks": "x"}, "true or false"),
        ({"tasks.implement.returns_to": "gone"}, "returns_to must name another task"),
        ({"workflows.plan.reviews": "x"}, "0 or more"),
        ({"workflows.change.steps": "x"}, "steps must list known tasks"),
        ({"tasks.gone.model": "x"}, "gone isn't in tasks.yaml any more"),
        ({"workflows.gone.reviews": 1}, "gone isn't in tasks.yaml any more"),
        ({"default_workflow": "gone"}, "unknown default_workflow"),
        *(
            ({name: "x"}, "only in tasks.yaml")
            for name in (
                "tasks.implement.skills",
                "workflows.change.check_once",
                "workflows.change.max_review_rounds",
                "go_live",
                "go_live.run",
                "tracker.repo",
                "code",
                "merge_requests",
                "worktrees",
                "tasks",
                "",
            )
        ),
    ],
)
def test_a_wrong_change_is_refused_and_nothing_is_saved(rig, changes, why):  # noqa: F811
    change(rig, wake_lead_minutes=20)
    before, used = text_of(rig), rig.project
    answer = page(rig).post("/api/settings", json={"changes": changes})
    assert answer.status_code == 400 and why in answer.json()["detail"]
    assert (text_of(rig), rig.project) == (before, used)


def test_the_rules_of_tasks_yaml_count_for_the_two_together(rig, tmp_path):  # noqa: F811
    rig.project = replace(rig.project, worktrees=False)
    answer = page(rig).post("/api/settings", json={"changes": {"max_parallel": 2}})
    assert answer.status_code == 400 and "needs worktrees" in answer.json()["detail"]
    path = tmp_path / "tasks.yaml"
    path.write_text(TASKS.replace("max_parallel: 1", "max_parallel: 2\nworktrees: false"))
    with pytest.raises(TaskError, match="needs worktrees"):
        load_project(path)
    change(rig, tasks__implement__model="gpt-6", tasks__implement__effort="high")
    answer = page(rig).post("/api/settings/back", json={"setting": "tasks.implement.model"})
    assert answer.status_code == 400 and "effort needs a model" in answer.json()["detail"]
    assert rig.project.tasks["implement"].model == "gpt-6"


# Work that's going on.


def test_a_step_at_work_is_left_alone(rig):  # noqa: F811
    worktree(rig)
    reply(rig, "Nothing to ask.\nT3RIG DONE")
    rig.tick()
    at_work(rig, "1")
    run, launched, sent = dict(rig.runs["1"]), len(rig.t3.launched), len(rig.t3.sent)
    change(rig, tasks__implement__model="gpt-6", tasks__implement__effort="high")
    rig.tick()
    rig = restart(rig)
    rig.tick()
    assert rig.runs["1"] == run
    assert (len(rig.t3.launched), len(rig.t3.sent)) == (launched, sent)
    assert running(rig) == 1
    reply(rig, "Built.\nT3RIG DONE")
    assert states(rig) == {"1": "review"}
    reply(rig, "Wrong.\nT3RIG CHANGES")  # Only now the new model counts.
    rig.tick()
    assert rig.t3.launched[-1]["modelSelection"]["model"] == "gpt-6"
    assert any("had another model and effort" in text for text in rig.board.notes["1"])


def test_fewer_places_stop_nothing(rig):  # noqa: F811
    ready(rig, "2", "3")
    worktree(rig)
    change(rig, max_parallel=2)
    rig.tick()
    at_work(rig, "1")
    at_work(rig, "2")
    change(rig, max_parallel=1)
    rig.tick()
    assert states(rig) == {"1": "running", "2": "running", "3": "ready"}
    assert running(rig) == 2
    reply(rig, "Nothing to ask.\nT3RIG DONE", "1")
    rig.tick()
    assert "thread" not in rig.runs["1"]  # It got no place yet, so its builder waits for #2.
    assert note(rig, "1") == "Starts when #2's agents are done or ask something"


# The page.


def test_the_page_shows_each_setting(rig):  # noqa: F811
    client = page(rig)
    assert 'href="/settings"' in client.get("/board").text
    change(rig, tasks__implement__model="<b>", max_parallel=2)
    shown = client.get("/settings").text
    field = shown.partition('name="max_parallel"')[2].partition(">")[0]
    assert 'value="2"' in field and 'data-seen="2"' in field
    assert 'value="&lt;b&gt;"' in shown and 'value="<b>' not in shown
    assert 'name="tasks.review.effort"' in shown and ".instructions" not in shown


def test_the_page_shows_the_number_of_each_workflow_with_checks(rig):  # noqa: F811
    shown = page(rig).get("/settings").text
    field = shown.partition(f'name="{REVIEWS}"')[2].partition(">")[0]
    assert 'value="2"' in field and 'min="0"' in field
    assert "workflows.plan" not in shown and "No checks" in shown
    assert "With 0 none runs" in shown


def test_only_t3rigs_own_page_can_change_settings(rig):  # noqa: F811
    change(rig, max_parallel=2)
    client = page(rig, headers={})
    changes = {"changes": {"max_parallel": 3}}
    assert client.post("/api/settings", json=changes).status_code == 403
    answer = client.post("/api/settings/back", json={"setting": "max_parallel"})
    assert answer.status_code == 403
    assert "max_parallel: 2" in text_of(rig)


# A model or effort that T3 doesn't know.

UNKNOWN = "Model gtp-6 is not advertised by provider codex. Did you mean gpt-6?"
EFFORT = "Model gpt-6 on provider codex rejected options: Option effort must be one of: low, high."
OLD = "Model gpt-6 needs provider codex at v2 or newer, but the detected CLI is v1."


def refusing(r, monkeypatch, text):
    """T3 refuses to launch a thread with a chosen model."""
    launch = r.t3.launch

    def refuse(**arguments):
        if "modelSelection" in arguments:
            raise T3Error(f"T3 refused t3_thread_launch: {text}")
        return launch(**arguments)

    monkeypatch.setattr(r.t3, "launch", refuse)


@pytest.mark.parametrize("reason", [UNKNOWN, EFFORT, OLD])
@pytest.mark.parametrize("as_json", [False, True])
def test_a_model_t3_refuses_stops_its_card_only(rig, monkeypatch, reason, as_json):  # noqa: F811
    text = json.dumps({"code": "x", "message": reason, "_tag": "y"}, separators=(",", ":"))
    refusing(rig, monkeypatch, text if as_json else reason)
    ready(rig, "2")
    change(rig, **{"tasks__ready-check__model": "gtp-6"})
    rig.tick()  # Without an error, so other cards and the update helper go on.
    assert states(rig) == {"1": "blocked", "2": "blocked"} and not rig.runs
    assert f"model or effort: {reason} Change it" in rig.board.notes["1"][-1]
    back(rig, "tasks.ready-check.model")
    to(rig, "1", "ready")
    rig.tick()
    assert states(rig)["1"] == "running"


def test_a_later_step_with_a_refused_model_stops_too(rig, monkeypatch):  # noqa: F811
    worktree(rig)
    refusing(rig, monkeypatch, UNKNOWN)
    change(rig, tasks__implement__model="gtp-6")
    reply(rig, "Nothing to ask.\nT3RIG DONE")
    rig.tick()
    assert states(rig) == {"1": "blocked"} and UNKNOWN in rig.board.notes["1"][-1]


def test_other_refusals_are_tried_again(rig, monkeypatch):  # noqa: F811
    change(rig, **{"tasks__ready-check__model": "gpt-6"})
    with monkeypatch.context() as broken:
        refusing(rig, broken, "Provider codex is not authenticated.")
        with pytest.raises(T3Error):
            rig.tick()
        assert states(rig) == {"1": "running"} and "thread" not in rig.runs["1"]
    rig.tick()
    assert "thread" in rig.runs["1"]
