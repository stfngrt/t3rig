"""The settings changed on the page are written into tasks.yaml, and count from the next decision or
step, without a restart and after one."""

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from importlib import resources

import pytest
from fastapi.testclient import TestClient

from t3rig.config.project import LOOK, load_project
from t3rig.pages.app import create_app
from t3rig.pages.page import BoardServer
from t3rig.pages.snapshot import snapshot
from t3rig.t3.t3 import T3Error
from t3rig.t3.threads import TaskError
from tests.work.test_merge_requests import (  # noqa: F401
    TASKS,
    build,
    merge,
    push_fix,
    replace_scheduler,
    reply,
    rig,
)
from tests.work.test_pause import CHANGE
from tests.work.test_places import SPEC, at_work, note, ready, specs, states, to, worktree  # noqa: F401
from tests.work.test_rounds import reviewed
from tests.work.test_scheduler import led, runner, to_lead  # noqa: F401


def page(r, headers=CHANGE):
    """Making the app takes longer than most tests, so each scheduler has only one."""
    if not hasattr(r, "app"):
        r.server = BoardServer(r, 30)
        r.app = create_app(r.server)
    r.server.board = snapshot(r)
    return TestClient(r.app, base_url="http://127.0.0.1", headers=headers)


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
    fresh.project = load_project(r.project.source)
    return fresh


def text_of(r):
    return r.project.source.read_text()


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
    assert text_of(rig) == TASKS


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
        project = replace(load_project(led.project.source), parallel=1, worktrees=False)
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
    r.project.source.write_text(text.replace(old, new))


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
    rig.project.source.touch()
    page(rig).post(
        "/api/settings", json={"changes": {"max_parallel": 5}, "seen": {"max_parallel": 5}}
    )
    assert rig.project.parallel == 5  # Taken into use as it is.


@pytest.mark.parametrize("broken", ["{", TASKS + "max_parallel: 2\nx: 1\n"])
def test_a_broken_file_is_left_alone_and_the_page_says_so(rig, broken):  # noqa: F811
    rig.project.source.write_text(broken)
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
    rig.project.source.chmod(0o444)
    assert "can't be written" in refused(rig, {"max_parallel": 3})
    assert text_of(rig) == TASKS and rig.project.parallel == 1


def test_a_symbolic_link_stays_one(rig, tmp_path):  # noqa: F811
    real = tmp_path / "real.yaml"
    rig.project.source.rename(real)
    rig.project.source.symlink_to(real)
    change(rig, max_parallel=3)
    assert rig.project.source.is_symlink() and "max_parallel: 3" in real.read_text()


def test_two_saves_at_once_are_both_kept(rig):  # noqa: F811
    client, names = page(rig), [f"tasks.{x}.model" for x in ("implement", "review", "plan")]

    def save(name):
        return client.post("/api/settings", json={"changes": {name: "gpt-6"}}).status_code

    with ThreadPoolExecutor() as pool:
        assert list(pool.map(save, names)) == [200] * 3
    assert text_of(rig).count("model: gpt-6") == 3
    assert [rig.project.tasks[x].model for x in ("implement", "review", "plan")] == ["gpt-6"] * 3


# What's refused.


WRONG = [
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
    ({"theme": "Pine"}, "theme must be one of harbour, pine"),
    ({"light_or_dark": True}, "light_or_dark must be one of device"),
    ({"board_layout": ["row"]}, "board_layout must be one of row, band"),
    ({"text_size": 2}, "text_size must be one of normal"),
    *(({"main_color": x}, "main_color must be a color") for x in ("navy", "#2b4", "#2b4c80 ", 7)),
    *(
        ({name: "x"}, "only in tasks.yaml")
        for name in (
            "tasks.implement.skills",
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
]


def test_a_wrong_change_is_refused_and_nothing_is_saved(rig):  # noqa: F811
    change(rig, wake_lead_minutes=20)
    before, used = text_of(rig), rig.project
    for changes, why in WRONG:
        assert why in refused(rig, changes), changes
        assert (text_of(rig), rig.project) == (before, used), changes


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


# How the pages look.


LOOKS = {
    "theme": "pine",
    "main_color": "#7A1F3d",
    "light_or_dark": "dark",
    "board_layout": "band",
    "text_size": "larger",
}


def test_the_look_is_on_every_page_after_a_restart_too_and_goes_back(rig):  # noqa: F811
    usual, chosen = (
        '<html lang="en" data-theme="harbour">',
        (
            '<html lang="en" data-theme="pine" data-own style="--own: #7A1F3d" data-mode="dark" '
            'data-text="larger">'
        ),
    )
    assert all(usual in page(rig).get(x).text for x in ("/", "/board", "/settings"))
    assert 'class="band"' not in page(rig).get("/board").text
    change(rig, **LOOKS)
    for r in (rig, restart(rig)):
        assert all(chosen in page(r).get(x).text for x in ("/", "/board", "/settings"))
        assert 'class="band"' in page(r).get("/board").text
    assert "theme: pine\n" in text_of(rig) and "main_color: '#7A1F3d'\n" in text_of(rig)
    change(rig, main_color=None)
    assert "main_color" not in text_of(rig) and "data-own" not in page(rig).get("/board").text
    for name in LOOKS:
        back(rig, name)
    assert text_of(rig) == TASKS and usual in page(rig).get("/").text


@pytest.mark.parametrize("name", LOOKS)
def test_a_wrong_look_in_the_file_is_refused_by_name(tmp_path, name):
    path = tmp_path / "tasks.yaml"
    path.write_text(f"{TASKS}\n{name}: #2b4c80\n")  # Without quotes, that's a comment.
    with pytest.raises(TaskError, match=f"^{name} must be "):
        load_project(path)


def test_every_theme_has_its_styles():
    styles = resources.files("t3rig").joinpath("pages/static/themes.css").read_text()
    assert set(re.findall(r'data-theme="(\w+)"', styles)) == set(LOOK["theme"])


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
    field = shown.partition('name="workflows.change.reviews"')[2].partition(">")[0]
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


def refusing(r, monkeypatch, text):
    """T3 refuses to launch a thread with a chosen model."""
    launch = r.t3.launch

    def refuse(**arguments):
        if "modelSelection" in arguments:
            raise T3Error(f"T3 refused t3_thread_launch: {text}")
        return launch(**arguments)

    monkeypatch.setattr(r.t3, "launch", refuse)


@pytest.mark.parametrize(("reason", "as_json"), [(UNKNOWN, True), (EFFORT, False)])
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
