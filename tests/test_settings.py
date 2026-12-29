"""The settings changed on the page count from the next decision or step, without a restart and
after one, and tasks.yaml is never written."""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_merge_requests import TASKS, build, merge, replace_scheduler, reply, rig  # noqa: F401
from test_pause import CHANGE
from test_places import SPEC, at_work, note, ready, specs, states, to, worktree  # noqa: F401
from test_rounds import reviewed
from test_scheduler import led, runner, to_lead  # noqa: F401

from t3rig.page import BoardServer, create_app
from t3rig.project import load_project
from t3rig.settings import read_changes, settings_file
from t3rig.t3 import T3Error
from t3rig.threads import TaskError


def page(r, host="127.0.0.1", headers=CHANGE):
    app = create_app(BoardServer(r, 30), host)
    return TestClient(app, base_url=f"http://{host}", headers=headers)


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
    fresh.configured = r.configured
    return fresh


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
    assert states(rig) == {"2": "running", "3": "ready"} and read_changes(rig.path) == {}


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
def test_the_review_rounds(rig, restarted):  # noqa: F811
    change(rig, workflows__change__max_review_rounds=1)
    rig = restart(rig) if restarted else rig
    reviewed(rig)
    assert states(rig) == {"1": "blocked"} and "Review limit" in rig.board.notes["1"][-1]


@both
def test_how_often_the_lead_is_woken(led, restarted):  # noqa: F811
    led.tick()
    led.t3.threads[0]["status"] = "running"
    change(led, wake_lead_minutes=10**15)  # More than Python's times can hold.
    if restarted:
        moment, led = led.moment, type(led)(led.configured, led.board, led.t3, led.path)
        led.moment, led.clock = moment, lambda: led.moment
    led.tick()
    led.moment += timedelta(minutes=20)
    led.tick()
    assert not to_lead(led)
    change(led, wake_lead_minutes=15)
    led.tick()
    assert "regular wake-up" in to_lead(led)[-1]
    back(led, "wake_lead_minutes")
    led.moment += timedelta(days=2)
    led.tick()
    assert len(to_lead(led)) == 1 and led.project.wake_lead is None


def test_only_what_differs_is_kept_and_tasks_yaml_isnt_written(rig):  # noqa: F811
    change(rig, max_parallel=3, workflows__change__max_review_rounds=2)
    assert read_changes(rig.path) == {"max_parallel": 3}
    rig.configured = replace(rig.configured, wake_lead=45)  # A later tasks.yaml.
    assert (rig.project.parallel, rig.project.wake_lead) == (3, 45)
    change(rig, max_parallel=1)
    assert read_changes(rig.path) == {}
    change(rig, wake_lead_minutes=None)  # Never, though tasks.yaml has a time.
    assert rig.project.wake_lead is None
    assert (rig.main / "tasks.yaml").read_text() == TASKS


# What's refused.


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"max_parallel": 0}, "positive integer"),
        ({"max_parallel": "2"}, "positive integer"),
        ({"max_parallel": True}, "positive integer"),
        ({"max_parallel": None}, "positive integer"),
        ({"wake_lead_minutes": 1.5}, "positive integer"),
        ({"workflows.change.max_review_rounds": -1}, "positive integer"),
        ({"workflows.change.max_review_rounds": None}, "positive integer"),
        ({"tasks.implement.model": " "}, "non-empty string"),
        ({"tasks.implement.effort": "high"}, "effort needs a model"),
        ({"tasks.implement.model": "gpt-6", "max_parallel": 0}, "positive integer"),
        ({"max_parallel": 2, "tasks.implement.mode": "full-access"}, "only in tasks.yaml"),
        *(
            ({name: "x"}, "only in tasks.yaml")
            for name in (
                "tasks.implement.provider",
                "tasks.implement.instructions",
                "tasks.implement.skills",
                "tasks.gone.model",
                "workflows.change.steps",
                "workflows.change.check_once",
                "workflows.gone.max_review_rounds",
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
    before = settings_file(rig.path).read_bytes()
    answer = page(rig).post("/api/settings", json={"changes": changes})
    assert answer.status_code == 400 and why in answer.json()["detail"]
    assert settings_file(rig.path).read_bytes() == before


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


# A file that doesn't fit.


@pytest.mark.parametrize("damage", [b"", b"{", b"\xff\xfe", b"[]", b"null", b"3", b"[" * 10**5])
def test_a_damaged_file_leaves_tasks_yaml(runner, damage):  # noqa: F811
    settings_file(runner.path).write_bytes(damage)
    runner.tick()
    assert runner.project == runner.configured and len(runner.t3.launched) == 1
    client = page(runner)
    assert "t3rig uses tasks.yaml" in client.get("/settings").text
    change(runner, wake_lead_minutes=5)
    assert "t3rig uses tasks.yaml" not in client.get("/settings").text


def test_what_doesnt_fit_is_left_out_and_the_rest_counts(runner):  # noqa: F811
    stored = {
        "tasks.gone.model": "gpt-6",
        "workflows.gone.max_review_rounds": 4,
        "tasks.implement.mode": "full-access",
        "tasks.review.effort": "high",  # Its model was removed from tasks.yaml since.
        "max_parallel": "many",
        "workflows.feature.max_review_rounds": 5,
    }
    settings_file(runner.path).write_text(json.dumps(stored))
    flow = replace(runner.configured.workflows["feature"], max_review_rounds=5)
    flows = runner.configured.workflows | {"feature": flow}
    assert runner.project == replace(runner.configured, workflows=flows)
    runner.tick()
    assert len(runner.t3.launched) == 1
    shown = page(runner).get("/settings").text
    assert "not used: review: effort needs a model." in shown and "gone" not in shown
    back(runner, "tasks.review.effort")
    back(runner, "max_parallel")
    assert "not used" not in page(runner).get("/settings").text


# The page.


def test_the_page_shows_each_setting_and_what_was_changed(rig):  # noqa: F811
    client = page(rig)
    assert "Changed here" not in client.get("/settings").text
    assert 'href="/settings"' in client.get("/board").text
    change(rig, tasks__implement__model="<b>", max_parallel=2)
    shown = client.get("/settings").text
    assert 'name="max_parallel" value="2"' in shown and "In tasks.yaml: 1" in shown
    assert 'value="&lt;b&gt;"' in shown and "In tasks.yaml: T3&#39;s default" in shown
    assert shown.count("Changed here.") == 2 and shown.count("data-back=") == 2
    assert 'name="tasks.review.effort"' in shown and "instructions" not in shown


def test_only_the_page_on_this_machine_can_change_settings(rig):  # noqa: F811
    change(rig, max_parallel=2)
    away, unmarked = page(rig, "10.0.0.2"), page(rig, headers={})
    for client in (away, unmarked):
        assert (
            client.post("/api/settings", json={"changes": {"max_parallel": 3}}).status_code == 403
        )
        answer = client.post("/api/settings/back", json={"setting": "max_parallel"})
        assert answer.status_code == 403
    assert read_changes(rig.path) == {"max_parallel": 2}
    shown = away.get("/settings").text.partition("<main>")[2]
    assert "<b>2</b>" in shown and "In tasks.yaml: 1" in shown
    assert "<input" not in shown and "<button" not in shown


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
