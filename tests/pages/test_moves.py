from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from t3rig.pages.app import create_app
from t3rig.pages.moves import MAX_ANSWER
from t3rig.pages.page import BoardServer
from t3rig.pages.snapshot import what_runs
from t3rig.services.boards import TrackerError
from t3rig.store import decisions
from tests.work.test_scheduler import checked, reply, runner, speccing  # noqa: F401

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


@pytest.mark.parametrize("to", ["", "done"])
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


def test_only_t3rigs_own_page_changes_cards(server, client):
    del client.headers["X-T3rig"]
    assert move(client, "ready", "done").status_code == choose(client, "").status_code == 403
    assert server.scheduler.board.rows["1"].state == "ready"


@pytest.mark.parametrize(
    ("origin", "to"),
    [("ready", "review"), ("nowhere", "done")],
)
def test_other_targets_are_refused(server, client, origin, to):
    assert move(client, origin, to).status_code == 400
    assert server.scheduler.board.rows["1"].state == "ready"


@pytest.mark.parametrize("to", ["", "ready"])
def test_moving_a_running_card_stops_its_agent(server, client, to):
    scheduler = server.scheduler
    scheduler.tick()
    thread = scheduler.runs["1"]["thread"]
    scheduler.t3.put(thread, status="running")
    server.refresh()
    assert "data-working" in server.fragment("board")
    assert move(client, "running", to).status_code == 200
    scheduler.tick()
    assert [t["threadId"] for t in scheduler.t3.settled] == [thread]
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
    panel = server.fragment("panel", "1")
    assert 'data-first="text"' in panel and ">The spec<" in panel
    assert 'form="approve-spec" data-accept' in panel and 'id="approve-spec"' in panel


def test_the_board_escapes_what_others_wrote(server, client):
    put(server, title="<script>x</script>", labels=frozenset({'workflow::"><b>'}))
    html = move(client, "ready", "done").text
    assert "<script>" not in html and "<b>" not in html


# A new card.


def write(client, **card):
    about = {"title": "Paint the fence", "text": "Green.\n\nDone when: it's green."}
    return client.post("/api/cards", json=about | card)


def made(server):
    (card,) = [card for i, card in server.scheduler.board.rows.items() if i != "1"]
    return card


def test_a_card_written_on_the_board_starts_from_ready(server, client):
    response = write(client, title=" Paint\n the fence ", choice="task::research", to="ready")
    assert response.json() == {"id": "2", "ref": "#2", "problem": ""}
    card = made(server)
    assert (card.title, card.labels) == ("Paint the fence", {"task::research"})
    assert card.body == "Green.\n\nDone when: it's green." and card.state == "ready"
    assert "Paint the fence" in server.fragment("panel", "2")  # At once, before a poll.
    (decision,) = decisions.read(server.scheduler.path, "2")
    assert (decision["what"], decision["about"]) == ("Approved", "Paint the fence")
    server.scheduler.project = replace(server.scheduler.project, parallel=2)
    server.scheduler.tick()
    assert server.scheduler.runs["2"]["choice"] == "task::research"
    assert any("Done when: it's green." in text for _, text in server.scheduler.t3.sent)


def test_a_card_created_in_not_started_is_no_yes(server, client):
    assert write(client).json()["problem"] == ""
    assert made(server).state is None and not made(server).labels
    assert not decisions.read(server.scheduler.path, "2")
    server.scheduler.tick()
    assert "2" not in server.scheduler.runs


@pytest.mark.parametrize(
    "wrong",
    [
        {"title": " \n"},
        {"title": "x" * 256},
        {"text": "x" * (MAX_ANSWER + 1)},
        {"choice": "workflow::nowhere"},
        {"to": "done"},
    ],
)
def test_a_card_that_cant_be_created_is_refused(server, client, wrong):
    assert write(client, **wrong).status_code == 400 and len(server.scheduler.board.rows) == 1


def test_without_a_default_workflow_a_card_in_ready_needs_one(server, client):
    server.scheduler.project = replace(server.scheduler.project, default=None)
    response = write(client, to="ready")
    assert response.status_code == 400 and "Choose a workflow" in response.json()["detail"]
    assert write(client).status_code == 200 and "no default workflow" in client.get("/board").text


def test_only_t3rigs_own_page_creates_cards(server, client):
    del client.headers["X-T3rig"]
    assert write(client).status_code == 403 and len(server.scheduler.board.rows) == 1


def test_a_card_is_never_created_twice(server, client, monkeypatch):
    board = server.scheduler.board
    create = board.create

    def lost(*args):
        create(*args)
        raise TrackerError("timed out")

    with monkeypatch.context() as patch:
        patch.setattr(board, "create", lost)
        response = write(client, choice="task::plan", to="ready")
    said = response.json()["detail"]
    assert response.status_code == 502 and "timed out" in said and "never created twice" in said
    assert made(server).state is None
    # Another workflow was chosen meanwhile.
    found = write(client, choice="task::research", to="ready").json()
    assert found == {"id": "2", "ref": "#2", "problem": ""}
    assert (made(server).state, made(server).labels) == ("ready", {"task::research"})
    # Only the answer was lost, and its agent has started since: it's left alone.
    board.rows["2"] = replace(board.rows["2"], state="running")
    found = write(client, choice="task::plan", to="ready").json()
    assert found["id"] == "2" and "No new card was made" in found["problem"]
    assert (made(server).state, made(server).labels) == ("running", {"task::research"})
    assert len(decisions.read(server.scheduler.path, "2")) == 1


def test_a_card_that_couldnt_be_moved_to_ready_says_so(server, client):
    server.scheduler.board.fail = True
    found = write(client, to="ready").json()
    assert found["id"] == "2" and "couldn't be moved to" in found["problem"]
    assert "offline" in found["problem"] and made(server).state is None
    assert not decisions.read(server.scheduler.path, "2")


def test_a_workflow_is_told_in_words(server):
    project = server.scheduler.project = checked()
    assert what_runs(project, "") == "implement, then review"
    assert what_runs(project, "workflow::spec") == (
        "an agent asks you and writes a spec. You approve it before anything is built"
    )
    assert what_runs(project, "task::implement") == "implement, without a review"
