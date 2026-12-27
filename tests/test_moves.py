from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_scheduler import reply, runner, speccing  # noqa: F401

from t3rig.boards import TrackerError
from t3rig.page import BoardServer, create_app

HEADERS = {"X-T3rig": "1"}


@pytest.fixture
def server(runner):  # noqa: F811
    server = BoardServer(runner, 30)
    runner.cards = {card.id: card for card in runner.board.cards()}
    server.refresh()
    return server


@pytest.fixture
def client(server):
    return TestClient(create_app(server), base_url="http://127.0.0.1", headers=HEADERS)


def move(client, origin, to, card="1"):
    return client.post(f"/api/cards/{card}/move", json={"from": origin, "to": to})


def choose(client, choice, card="1"):
    return client.post(f"/api/cards/{card}/workflow", json={"choice": choice})


def put(server, **changes):
    rows = server.scheduler.board.rows
    rows["1"] = replace(rows["1"], **changes)


def shown_in(server):
    return [c["state"] for c in server.board["columns"] for _ in c["cards"]]


@pytest.mark.parametrize("to", ["", "blocked", "done"])
def test_a_card_moves(server, client, to):
    response = move(client, "ready", to)
    assert response.status_code == 200 and 'data-id="1"' in response.text
    assert response.headers["content-type"].startswith("text/html")
    assert server.scheduler.board.rows["1"].state == (to or None)
    assert shown_in(server) == [to]
    assert not server.scheduler.t3.sent  # Moving doesn't poll.


def test_moving_to_ready_starts_the_work(server, client):
    put(server, state=None)
    assert move(client, "", "ready").status_code == 200
    assert not server.scheduler.runs
    server.scheduler.tick()
    assert server.scheduler.board.rows["1"].state == "running" and server.scheduler.runs["1"]


def test_an_out_of_date_page_changes_nothing(server, client):
    put(server, state="done")
    response = move(client, "ready", "blocked")
    assert response.status_code == 409
    assert response.json()["detail"] == "#1 has moved to Done in the meantime"
    assert server.scheduler.board.rows["1"].state == "done"
    assert shown_in(server) == ["done"]  # The page then gets the board as it is.
    server.scheduler.board.rows.clear()
    assert move(client, "done", "ready").status_code == 409
    assert choose(client, "").status_code == 409


def test_only_the_page_on_this_machine_changes_cards(server, client):
    del client.headers["X-T3rig"]
    assert move(client, "ready", "done").status_code == choose(client, "").status_code == 403
    client.headers["X-T3rig"] = "1"
    assert "<select" in server.fragment("board") and 'draggable="true"' in server.fragment("board")
    server.editable = False
    assert move(client, "ready", "done").status_code == choose(client, "").status_code == 403
    assert server.scheduler.board.rows["1"].state == "ready"
    html = server.fragment("board")
    assert not any(x in html for x in ("<select", "<button", 'draggable="true"', "data-drop"))


@pytest.mark.parametrize(
    ("origin", "to"),
    [("ready", "running"), ("ready", "review"), ("ready", "nowhere"), ("nowhere", "done")],
)
def test_other_targets_are_refused(server, client, origin, to):
    assert move(client, origin, to).status_code == 400
    assert server.scheduler.board.rows["1"].state == "ready"


@pytest.mark.parametrize("to", ["", "ready", "blocked", "done"])
def test_moving_a_running_card_stops_its_agent(server, client, to):
    scheduler = server.scheduler
    scheduler.tick()
    thread = scheduler.runs["1"]["thread"]
    scheduler.t3.put(thread, status="running")
    server.refresh()
    assert "data-working" in server.fragment("board")
    assert move(client, "running", to).status_code == 200
    scheduler.tick()
    assert [t["threadId"] for t in scheduler.t3.archived] == [thread]
    assert ("1" in scheduler.runs) == (to == "ready")  # Ready starts it afresh.


def test_choosing_a_workflow_swaps_the_label(server, client):
    put(server, labels=frozenset({"bug", "workflow::project"}))
    response = choose(client, "task::research")
    assert response.status_code == 200
    assert '<option value="task::research" selected>research</option>' in response.text
    rows = server.scheduler.board.rows
    assert rows["1"].labels == {"bug", "task::research"}
    assert choose(client, "").status_code == 200 and rows["1"].labels == {"bug"}
    assert choose(client, "workflow::project").status_code == 200
    assert rows["1"].labels == {"bug", "workflow::project"}
    put(server, labels=frozenset({"task::plan", "task::research", "workflow::project"}))
    assert choose(client, "task::plan").status_code == 200
    assert rows["1"].labels == {"task::plan"}
    assert choose(client, "bug").status_code == 400
    assert rows["1"].labels == {"task::plan"}


def test_a_running_card_keeps_its_workflow(server, client):
    server.scheduler.tick()
    response = choose(client, "task::plan")
    assert response.status_code == 409 and "working on #1" in response.json()["detail"]
    assert not server.scheduler.board.rows["1"].labels
    assert 'name="workflow"' not in server.fragment("board")


def test_a_tracker_failure_is_reported(server, client, monkeypatch):
    board = server.scheduler.board
    board.fail = True
    response = move(client, "ready", "done")
    assert response.status_code == 502 and response.json()["detail"] == "offline"
    assert shown_in(server) == ["ready"]

    def broken(*args, **kwargs):
        raise TrackerError("no labels today")

    monkeypatch.setattr(board, "update", broken)
    assert choose(client, "task::plan").json()["detail"] == "no labels today"
    monkeypatch.setattr(board, "cards", broken)
    assert move(client, "ready", "done").status_code == 502


def test_a_finished_spec_can_be_approved(speccing):  # noqa: F811
    server = BoardServer(speccing, 30)
    speccing.tick()
    reply(speccing, "spec\nT3RIG DONE")
    speccing.tick()
    server.refresh()
    assert "data-approve" not in server.fragment("board")
    reply(speccing, "clear\nT3RIG DONE")
    server.refresh()
    assert "data-approve" in server.fragment("board")


def test_the_board_escapes_what_others_wrote(server, client):
    put(server, title="<script>x</script>", labels=frozenset({'workflow::"><b>'}))
    html = move(client, "ready", "done").text
    assert "<script>" not in html and "<b>" not in html
