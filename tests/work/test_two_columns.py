"""A card with two column labels stops by itself, and nothing else does. The labels are read by the
real GitLab and GitHub adapters; only the call to the forge's own CLI is replaced."""

import re
from dataclasses import replace
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from t3rig.cli import main
from t3rig.config.project import load_project
from t3rig.pages.app import create_app
from t3rig.pages.page import BoardServer
from t3rig.pages.paper import gather
from t3rig.services import TRACKERS
from t3rig.store.state import save_state
from t3rig.work.scheduler import Scheduler, lead_file, poll_file
from tests.helpers.memory_t3 import MemoryT3
from tests.work.test_scheduler import EXAMPLE

NOTE = "n two columns, Ready and Done: remove one of the labels in the tracker"  # In or in.


class Tracker:
    """The issues behind `glab` and `gh`: each card's labels, and every change made."""

    def __init__(self, kind):
        self.kind = kind
        self.labels = {"1": {"Ready", "Done"}, "2": {"Ready"}}
        self.writes = []  # The ids of the cards that were changed or commented on.

    def __call__(self, command, *, json_output=True):
        if command[:3] == ["gh", "issue", "edit"]:
            card, flags = command[3], dict(zip(command[6::2], command[7::2], strict=True))
            return self.change(card, flags.get("--add-label"), flags.get("--remove-label"))
        path = command[2]
        if path == "user":
            return {"id": 1}
        if "/events?" in path or "/issues/comments?" in path:
            return []
        card = re.search(r"/issues/(\d+)", path)
        if card and "PUT" in command:
            fields = dict(x.split("=", 1) for x in command if re.match(r"\w+_labels=", x))
            return self.change(card[1], fields.get("add_labels"), fields.get("remove_labels"))
        if card and "POST" in command:
            self.writes.append(card[1])
            return {}
        return [] if card else [self.row(i, x) for i, x in self.labels.items()]

    def change(self, card, add, remove):
        self.writes.append(card)
        self.labels[card] = self.labels[card] - {remove} | ({add} if add else set())
        return {}

    def row(self, card, labels):
        row = {"title": f"Title {card}", "labels": sorted(labels)}
        if self.kind == "gitlab":
            return row | {"iid": int(card), "description": "", "web_url": f"url{card}"}
        names = [{"name": x} for x in row["labels"]]
        return row | {"number": int(card), "body": "", "html_url": f"url{card}", "labels": names}


both_hosts = pytest.mark.parametrize("tracker", ["gitlab", "github"], indirect=True)


@pytest.fixture
def tracker(request, monkeypatch):
    tracker = Tracker(getattr(request, "param", "gitlab"))
    monkeypatch.setattr("t3rig.services.forge.run_json", tracker)
    return tracker


@pytest.fixture
def runner(tracker, tmp_path):
    project = load_project(EXAMPLE)
    config = replace(project.tracker, kind=tracker.kind)
    project = replace(project, tracker=config, cwd=tmp_path, parallel=1, worktrees=False)
    board = TRACKERS[tracker.kind].connect(config)
    runner = Scheduler(project, board, MemoryT3(provider="codex"), tmp_path / "runs.json")
    save_state(lead_file(runner.path), {"thread": "lead"})
    runner.t3.put("lead", threadId="lead")
    return runner


def to_lead(runner):
    return [text for thread, text in runner.t3.sent if thread == "lead"]


def finish(runner, card, text):
    thread = runner.runs[card]["thread"]
    runner.t3.say(thread, text)
    runner.t3.put("t", threadId=thread, status="completed")


@both_hosts
def test_another_ready_card_still_starts(runner, tracker):
    runner.tick()  # Raises nothing, so it counts as a poll that worked.
    assert tracker.labels == {"1": {"Ready", "Done"}, "2": {"In progress"}}
    assert runner.runs.keys() == {"2"} and "1" not in tracker.writes
    assert poll_file(runner.path).exists() and runner.failing is None


@both_hosts
def test_running_work_is_kept_and_its_result_waits_for_one_label(runner, tracker):
    tracker.labels["1"] = {"Ready"}
    runner.tick()
    thread = runner.runs["1"]["thread"]
    runner.t3.put("t", threadId=thread, status="running")
    tracker.labels["1"] = {"In progress", "Done"}
    tracker.writes.clear()
    runner.tick()
    assert runner.runs["1"]["thread"] == thread and not runner.t3.settled
    assert "2" not in runner.runs  # It still takes the only place.
    finish(runner, "1", "built\nT3RIG DONE")
    runner.tick()
    assert not tracker.writes and runner.runs["1"]["step"] == 0
    tracker.labels["1"] = {"In progress"}
    runner.tick()
    assert tracker.labels["1"] == {"In review"} and runner.runs["1"]["step"] == 1


def test_a_label_left_in_another_column_withdraws_the_work_as_before(runner, tracker):
    tracker.labels = {"1": {"Ready"}}
    runner.tick()
    tracker.labels["1"] = {"In progress", "Done"}
    runner.tick()
    tracker.labels["1"] = {"Done"}
    runner.tick()
    assert not runner.runs and runner.t3.settled


def test_a_plan_waits_for_a_child_in_done_and_another_column(runner, tracker):
    tracker.labels = {"1": {"Ready", "workflow::project"}, "2": {"Ready", "Done"}}
    runner.tick()
    finish(runner, "1", "T3RIG WAIT #2")
    runner.tick()
    runner.tick()
    assert runner.runs["1"]["children"] == ["2"]
    tracker.labels["2"] = {"Done"}
    runner.tick()
    assert "children" not in runner.runs["1"]


def test_the_lead_hears_once_until_it_comes_back(runner, tracker):
    del tracker.labels["2"]
    message = f"t3rig: card #1 is i{NOTE}. url1"
    runner.tick()
    runner.tick()
    assert to_lead(runner) == [message]
    runner = Scheduler(runner.project, runner.board, runner.t3, runner.path)
    runner.tick()
    labels = tracker.labels.pop("1")  # Paging skipped it once.
    runner.tick()
    tracker.labels["1"] = labels
    runner.tick()
    assert to_lead(runner) == [message]
    tracker.labels["1"] = {"Done"}
    runner.tick()
    tracker.labels["1"] = {"Ready", "Done"}
    runner.tick()
    assert to_lead(runner) == [message, message]


def test_a_lost_card_isnt_told_again_after_two_columns(runner, tracker):
    tracker.labels = {"1": {"In review"}}
    runner.tick()
    tracker.labels["1"] = {"In review", "Done"}
    runner.tick()
    tracker.labels["1"] = {"In review"}
    runner.tick()
    assert len([text for text in to_lead(runner) if "has no run" in text]) == 1


def test_the_pages_show_it_once_with_both_names(runner, tracker):
    server = BoardServer(runner, 30)
    server.step()
    first = server.board["columns"][0]
    assert first["name"] == "Two columns" and [c["id"] for c in first["cards"]] == ["1"]
    board = server.fragment("board")
    assert board.count('data-id="1"') == 1 and f"I{NOTE}" in board
    article = board.partition('data-id="1"')[2].partition("</article>")[0]
    assert not any(x in article for x in ("<select", "<button", 'draggable="true"'))
    assert f"I{NOTE}" in server.fragment("needs") and "Title 1" in server.fragment("needs")
    assert "1 card needs you" in server.fragment("summary")
    tracker.labels["1"] = {"Done"}
    server.step()
    assert "Two columns" not in server.fragment("board")


def test_all_the_columns_are_named(runner, tracker):
    tracker.labels["1"] = {"Ready", "In review", "Done"}
    server = BoardServer(runner, 30)
    server.step()
    note = "In 3 columns, Ready, In review and Done: remove all but one of the labels"
    assert note in server.fragment("needs")


@pytest.mark.parametrize(
    ("action", "body"),
    [
        ("move", {"from": "", "to": "ready"}),
        ("move", {"from": "ready", "to": "done"}),
        ("workflow", {"choice": "task::plan"}),
    ],
)
def test_the_server_refuses_to_change_it(runner, tracker, action, body):
    server = BoardServer(runner, 30)
    client = TestClient(create_app(server), base_url="http://127.0.0.1", headers={"X-T3rig": "1"})
    response = client.post(f"/api/cards/1/{action}", json=body)
    assert response.status_code == 409 and NOTE in response.json()["detail"]
    assert not tracker.writes


def test_the_paper_and_preview_list_it(runner, tracker, monkeypatch, capsys):
    facts = gather(runner, datetime.now().astimezone())
    assert [(x["title"], x["need"]) for x in facts["needs"]] == [("Title 1", f"I{NOTE}")]
    gitlab = replace(TRACKERS["gitlab"], connect=lambda config: runner.board)
    monkeypatch.setitem(TRACKERS, "gitlab", gitlab)
    assert main(["preview", str(EXAMPLE)]) == 0
    assert f"#1 [Ready, Done] Title 1: i{NOTE}" in capsys.readouterr().out
