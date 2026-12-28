"""While t3rig is paused, agents finish their step and nothing new starts. After resume, everything
goes on from the board as it is then."""

import json
import threading
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_merge_requests import build, live_rig, merge, replace_scheduler, rig, worktree  # noqa: F401
from test_merge_requests import reply as mr_reply
from test_paper import desk  # noqa: F401
from test_places import note, ready, states, to
from test_scheduler import EXAMPLE, again, led, reply, runner, speccing, to_lead  # noqa: F401
from test_talks import rounds, talking, thread, turn  # noqa: F401

from t3rig.boards import MergeRequest
from t3rig.cli import main
from t3rig.page import BoardServer, create_app
from t3rig.pause import pause, pause_file, read_pause, resume
from t3rig.project import load_project
from t3rig.scheduler import Scheduler, lead_file, state_file
from t3rig.state import save_state

CHANGE = {"X-T3rig": "1"}


def hold(r):
    assert pause(r.path, "from the board page")


def go_on(r):
    assert resume(r.path)
    r.tick()


def to_agents(r):
    return [message for message in r.t3.sent if message[0] != "lead"]


def nothing_starts(r, polls=3):
    """Poll, and check that no thread starts and no step's thread is sent anything."""
    before = len(r.t3.launched), to_agents(r)
    for _ in range(polls):
        r.tick()
    assert (len(r.t3.launched), to_agents(r)) == before


def started(r):
    """The tasks whose threads were started, oldest first."""
    return [arguments["title"].split()[-2] for arguments in r.t3.launched]


# What waits.


def test_a_card_in_ready_waits_untouched(runner):  # noqa: F811
    notes = list(runner.board.notes["1"])
    hold(runner)
    nothing_starts(runner)
    assert runner.board.rows["1"].state == "ready" and runner.board.notes["1"] == notes
    assert note(runner, "1") == "Starts after resume"
    go_on(runner)
    assert runner.board.rows["1"].state == "running" and len(runner.t3.launched) == 1


@pytest.mark.parametrize(
    ("ending", "column", "following"), [("DONE", "review", "review"), ("CHANGES", "running", "")]
)
def test_a_step_finishes_and_the_next_one_waits(runner, ending, column, following):  # noqa: F811
    runner.tick()
    if ending == "CHANGES":
        reply(runner, "T3RIG DONE")
        runner.tick()
    count = len(runner.t3.launched)
    hold(runner)
    reply(runner, f"my report\nT3RIG {ending}")
    assert "my report" in runner.board.notes["1"][-1]
    assert runner.board.rows["1"].state == column
    nothing_starts(runner)
    assert note(runner, "1") == "Goes on after resume"
    go_on(runner)
    runner.tick()
    if following:
        assert len(runner.t3.launched) == count + 1 and started(runner)[-1] == following
    else:  # Back in the builder's own thread.
        assert len(runner.t3.launched) == count
        assert to_agents(runner)[-1][1].startswith("Back to implement")


def test_a_card_whose_child_cards_are_done_waits_without_a_place(runner):  # noqa: F811
    rows = runner.board.rows
    rows["1"] = replace(rows["1"], labels=frozenset({"workflow::project"}))
    rows["2"] = replace(rows["1"], id="2", labels=frozenset({"task::research"}), state="running")
    runner.tick()
    reply(runner, "T3RIG WAIT #2")
    assert note(runner, "1") == "Waiting for #2"
    hold(runner)
    rows["2"] = replace(rows["2"], state="done")
    nothing_starts(runner)
    assert runner.runs["1"]["children"] == ["2"] and not runner.taken()
    assert note(runner, "1") == "Goes on after resume"
    go_on(runner)
    assert "Child #2 reached Done" in to_agents(runner)[-1][1]


def test_a_builder_that_waited_for_a_place(rig):  # noqa: F811
    ready(rig, "2")
    worktree(rig, "1")
    mr_reply(rig, "1. Blue?", "1")
    build(rig, "2")
    to(rig, "1", "ready")
    rig.tick()
    mr_reply(rig, "T3RIG DONE", "1")
    assert note(rig, "1") == "Starts when #2 is merged"
    hold(rig)
    assert note(rig, "1") == "Starts after resume, once #2 is merged"
    merge(rig, "2")
    nothing_starts(rig)
    assert rig.board.closed == ["2"] and note(rig, "1") == "Starts after resume"
    go_on(rig)
    assert started(rig)[-1] == "implement"


def test_an_answered_question_round(talking):  # noqa: F811
    turn(talking, "1. Blue?")
    hold(talking)
    talking.board.comment("1", "green please")
    to(talking, "1", "ready")
    nothing_starts(talking)
    assert talking.board.rows["1"].state == "ready" and not talking.working()
    assert note(talking, "1") == "Goes on after resume"
    go_on(talking)
    assert "green please" in talking.t3.sent[-1][1]
    assert talking.board.rows["1"].state == "running"


def test_a_no_at_a_merge_request(rig):  # noqa: F811
    build(rig)
    hold(rig)
    to(rig, "1", "ready")
    rig.board.mr_notes["1"] = [(10, "Rename it")]
    rig.board.requests["issue-1"] = replace(rig.board.requests["issue-1"], conflict=True)
    nothing_starts(rig)
    assert states(rig) == {"1": "ready"} and note(rig, "1") == "Goes on after resume"
    go_on(rig)
    text = to_agents(rig)[-1][1]
    assert text.startswith("Back to implement") and "Rename it" in text and "said no" in text


@pytest.mark.parametrize("problem", [{"behind": True}, {"conflict": True}, {"pipeline": "failed"}])
def test_a_merge_request_that_cant_be_merged(rig, problem):  # noqa: F811
    build(rig)
    hold(rig)
    fine = rig.board.requests["issue-1"]
    rig.board.requests["issue-1"] = replace(fine, **problem)
    nothing_starts(rig)
    assert states(rig) == {"1": "approve"}
    go_on(rig)
    assert to_agents(rig)[-1][1].startswith("Back to implement")
    assert states(rig) == {"1": "running"}


def test_a_merge_request_that_is_fine_again_stays(rig):  # noqa: F811
    build(rig)
    hold(rig)
    fine = rig.board.requests["issue-1"]
    rig.board.requests["issue-1"] = replace(fine, behind=True)
    rig.tick()
    rig.board.requests["issue-1"] = fine
    count = len(rig.t3.launched)
    go_on(rig)
    assert states(rig) == {"1": "approve"} and len(rig.t3.launched) == count


# When the pause begins.


def test_a_pause_outlasts_a_restart(runner):  # noqa: F811
    hold(runner)
    since = read_pause(runner.path)
    fresh = Scheduler(runner.project, runner.board, runner.t3, runner.path)
    nothing_starts(fresh)
    assert read_pause(fresh.path) == since
    assert not pause(fresh.path, "by the lead") and read_pause(fresh.path) == since


def test_a_pause_in_the_middle_of_a_poll(runner):  # noqa: F811
    runner.project = replace(runner.project, parallel=2)
    rows, move = runner.board.rows, runner.board.move
    rows["2"] = replace(rows["1"], id="2")

    def moved(card, state):
        move(card, state)
        pause(runner.path, "from the board page")

    runner.board.move = moved
    nothing_starts(runner)
    assert states(runner) == {"1": "running", "2": "ready"}  # #1 was caught before its start.
    runner.board.move = move
    go_on(runner)
    assert len(runner.t3.launched) == 2 and "user comment" in to_agents(runner)[0][1]
    runner.tick()
    assert len(runner.t3.launched) == 2


def test_a_builder_caught_before_its_start_keeps_its_reason(rig):  # noqa: F811
    build(rig)
    move = rig.board.move

    def moved(card, state):
        move(card, state)
        pause(rig.path, "from the board page")

    rig.board.move = moved
    rig.board.requests["issue-1"] = replace(rig.board.requests["issue-1"], conflict=True)
    nothing_starts(rig)
    assert states(rig) == {"1": "running"}
    rig.board.move = move
    rig = replace_scheduler(rig)
    go_on(rig)
    assert "it has a conflict" in to_agents(rig)[-1][1]


# What goes on.


@pytest.mark.parametrize("said_no", [False, True])
def test_a_merge_goes_live(rig, said_no):  # noqa: F811
    went = live_rig(rig)
    build(rig)
    hold(rig)
    if said_no:
        to(rig, "1", "ready")
        rig.tick()
    merge(rig)
    nothing_starts(rig)
    assert went.read_text() == "live\n" and rig.board.closed == ["1"] and not rig.runs


def test_a_failed_go_live_is_tried_again(rig):  # noqa: F811
    went = live_rig(rig, run="test -e ../fixed && echo live >> ../went-live")
    build(rig)
    hold(rig)
    merge(rig)
    rig.tick()
    assert states(rig) == {"1": "blocked"}
    (rig.main.parent / "fixed").touch()
    to(rig, "1", "ready")
    nothing_starts(rig)
    assert went.read_text() == "live\n" and rig.board.closed == ["1"]


@pytest.mark.parametrize("where", ["ready", "running", "conversation"])
@pytest.mark.parametrize("end", ["closed", None])
def test_a_card_taken_away_is_dropped(talking, where, end):  # noqa: F811
    if where == "ready":
        talking.board.rows["1"] = replace(talking.board.rows["1"], state=None)
        talking.tick()
        to(talking, "1", "ready")
    elif where == "conversation":
        turn(talking, "1. Blue?")
        to(talking, "1", "ready")
    else:
        talking.t3.put("", threadId=thread(talking), status="running")
    hold(talking)
    talking.tick()
    if end == "closed":
        talking.board.rows.clear()
    else:
        to(talking, "1", None)
    nothing_starts(talking)
    assert not talking.runs and not talking.working()
    count = len(talking.t3.launched)
    go_on(talking)
    assert len(talking.t3.launched) == count
    assert all(t["status"] != "running" for t in talking.t3.settled)


# A conversation held in Ready that was answered in T3 too.

T3_ANSWER = "run:from-t3"


def told(r):
    return [text for text in to_lead(r) if "were answered in T3" in text]


def restart(r):
    return Scheduler(r.project, r.board, r.t3, r.path)


@pytest.fixture
def held(talking):  # noqa: F811
    """The card waits in Ready, and its agent works on an answer from T3."""
    turn(talking, "1. Blue?")
    hold(talking)
    to(talking, "1", "ready")
    talking.tick()
    at_work(talking, T3_ANSWER)
    talking.tick()
    return talking


def at_work(r, run_id):
    r.t3.put("", threadId=thread(r), status="running", activeRunId=run_id, latestRunId=run_id)


def ends(r, run_id, text):
    r.t3.say(thread(r), text, run_id=run_id)
    r.t3.put("", threadId=thread(r), status="completed", activeRunId=None)


@pytest.mark.parametrize("comments", [False, True])
def test_the_lead_hears_once_of_an_answer_in_t3(held, comments):
    assert held.working() == ["1"]
    nothing_starts(held)
    held = restart(held)
    nothing_starts(held)
    ends(held, T3_ANSWER, "2. Dark?")
    nothing_starts(held)
    held = restart(held)
    nothing_starts(held)
    assert len(told(held)) == 1 and not held.working()
    assert held.board.rows["1"].state == "ready" and not rounds(held, "2. Dark?")
    if comments:
        held.board.comment("1", "green please")
    go_on(held)
    held.tick()
    assert len(told(held)) == 1


def test_each_round_answered_in_t3_is_told(held):
    ends(held, T3_ANSWER, "2. Dark?")
    go_on(held)
    assert held.board.rows["1"].state == "blocked" and len(told(held)) == 1
    at_work(held, "run:second")
    held.tick()
    assert len(told(held)) == 2


OLDER = ["2. Dark?", "## Intent\nold\nT3RIG DONE"]


@pytest.mark.parametrize("busy", [False, True])
@pytest.mark.parametrize("older", OLDER)
def test_comments_win_over_an_older_reply(held, older, busy):
    held.board.comment("1", "green please")
    if not busy:
        ends(held, T3_ANSWER, older)
        held.tick()
    go_on(held)
    sent = [text for text in to_agents(held) if "green please" in text[1]]
    assert len(sent) == 1
    if busy:
        held.tick()
        ends(held, T3_ANSWER, older)
    for _ in range(2):
        nothing_starts(held)
        assert held.board.rows["1"].state == "running" and "thread" in held.runs["1"]
        assert not rounds(held, "2. Dark?") and "old" not in held.board.rows["1"].body
        held = restart(held)
    at_work(held, "run:comments")
    held.tick()
    ends(held, "run:comments", "3. Green, then. Matte?")
    held.tick()
    assert len(rounds(held, "3. Green, then")) == 1 and held.board.rows["1"].state == "blocked"
    held.tick()
    assert len(rounds(held, "3. Green, then")) == 1 and not rounds(held, "2. Dark?")


def test_comments_that_couldnt_be_sent_ignore_nothing(held, monkeypatch):
    held.board.comment("1", "green please")
    ends(held, T3_ANSWER, "2. Dark?")
    send = held.t3.send
    monkeypatch.setattr(held.t3, "send", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        go_on(held)
    monkeypatch.setattr(held.t3, "send", send)
    assert "before" not in held.runs["1"]
    held.tick()
    assert "green please" in to_agents(held)[-1][1]


@pytest.mark.parametrize("busy", [False, True])
@pytest.mark.parametrize("text", OLDER)
def test_without_comments_the_reply_counts(held, text, busy):
    sent = to_agents(held)
    if not busy:
        ends(held, T3_ANSWER, text)
        held.tick()
    go_on(held)
    if busy:
        assert held.board.rows["1"].state == "running"
        ends(held, T3_ANSWER, text)
        held.tick()
    assert to_agents(held) == sent
    if "DONE" in text:
        assert held.board.rows["1"].body.startswith("## Intent\nold")
        assert held.board.rows["1"].state == "review"
    else:
        assert len(rounds(held, text)) == 1 and held.board.rows["1"].state == "blocked"


def test_an_answer_in_t3_goes_on_while_paused(talking):  # noqa: F811
    turn(talking, "1. Blue?")
    hold(talking)
    at_work(talking, T3_ANSWER)
    talking.tick()
    assert talking.board.rows["1"].state == "running" and talking.working() == ["1"]
    ends(talking, T3_ANSWER, "2. Dark?")
    talking.tick()
    assert len(rounds(talking, "2. Dark?")) == 1 and talking.board.rows["1"].state == "blocked"


# The lead and the paper.


def test_no_wake_up_but_other_messages(led):  # noqa: F811
    led.project = replace(led.project, wake_lead=30)
    led.tick()
    led.t3.threads[0]["status"] = "running"
    hold(led)
    led.moment += timedelta(hours=2)
    nothing_starts(led)
    assert to_lead(led) == []
    reply(led, "Which one?\nT3RIG BLOCKED")
    assert ["is now in Needs answer" in text for text in to_lead(led)] == [True]
    led.moment += timedelta(hours=2)
    go_on(led)
    assert "regular wake-up" in to_lead(led)[-1]


def test_a_paper_that_came_due_is_written_after_resume(desk, monkeypatch):  # noqa: F811
    server = BoardServer(desk, 60)
    wrote = []
    monkeypatch.setattr(server, "start_paper", lambda: wrote.append(1))
    monkeypatch.setattr(desk, "tick", lambda: None)
    server.schedule("00:00")
    hold(desk)
    server.step()
    assert not wrote
    resume(desk.path)
    server.step()
    assert wrote == [1] and server.tried == datetime.now().astimezone().date()


# The pause file.


@pytest.mark.parametrize(
    "damage",
    [b"", b"{", b"\xff\xfe", b"[]", b"null", b"{}", b'{"since": "x", "by": "y"}', b'{"since": 1}'],
)
def test_a_damaged_pause_file_counts_as_paused(runner, damage):  # noqa: F811
    runner.tick()
    pause_file(runner.path).write_bytes(damage)
    reply(runner, "T3RIG DONE")
    nothing_starts(runner)
    assert runner.board.rows["1"].state == "review" and runner.runs
    server = BoardServer(runner, 30)
    client = TestClient(create_app(server), base_url="http://127.0.0.1", headers=CHANGE)
    assert client.get("/api/board").json()["paused"] == {"since": "", "by": ""}
    assert "the pause file can't be read" in client.get("/board").text
    assert not pause(runner.path, "by the lead")
    assert client.post("/api/resume").json() == {"paused": None}
    runner.tick()
    assert len(runner.t3.launched) == 2


# The pages and the commands.


def test_pausing_from_the_page_doesnt_wait_for_a_poll(runner):  # noqa: F811
    server = BoardServer(runner, 30)
    server.step()
    client = TestClient(create_app(server), base_url="http://127.0.0.1", headers=CHANGE)
    locked, over = threading.Event(), threading.Event()

    def poll():
        with server.lock:
            locked.set()
            over.wait(20)

    held = threading.Thread(target=poll)
    held.start()
    locked.wait()
    try:
        answers = []
        asking = threading.Thread(target=lambda: answers.append(client.post("/api/pause")))
        asking.start()
        asking.join(10)
        assert answers and answers[0].json()["paused"]["by"] == "from the board page"
        assert client.get("/api/board").json()["paused"] == answers[0].json()["paused"]
        for page in ("/", "/board", "/needs", "/archive"):
            shown = client.get(page).text.partition("<main>")[2]
            assert "Paused" in shown and "from the board page" in shown and "/api/resume" in shown
            assert ">#1</a>." in shown  # Its agent is still at work.
    finally:
        over.set()
        held.join()
    reply(runner, "T3RIG DONE")
    assert "No agent is working" in server.fragment("pause")
    assert client.post("/api/resume").json() == {"paused": None}
    assert client.get("/api/board").json()["paused"] is None
    assert "Paused" not in client.get("/board").text


def test_only_the_page_on_this_machine_can_pause(runner):  # noqa: F811
    here = TestClient(create_app(BoardServer(runner, 30)), base_url="http://127.0.0.1")
    app = create_app(BoardServer(runner, 30), "10.0.0.2")
    away = TestClient(app, base_url="http://10.0.0.2", headers=CHANGE)
    assert "/api/pause" in here.get("/board").text and "/api/pause" not in here.get("/needs").text
    assert here.post("/api/pause").status_code == away.post("/api/pause").status_code == 403
    assert not read_pause(runner.path)
    hold(runner)
    assert here.post("/api/resume").status_code == away.post("/api/resume").status_code == 403
    page = away.get("/board").text
    assert read_pause(runner.path) and "Paused" in page
    assert "/api/pause" not in page and "/api/resume" not in page


def test_the_commands(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    path = state_file(load_project(EXAMPLE))

    def run(command):
        assert main([command, str(EXAMPLE)]) == 0
        return capsys.readouterr().out

    assert "isn't paused" in run("resume")
    assert run("pause").startswith("Paused ")
    first = read_pause(path)
    assert first["by"] == "from the command line"
    monkeypatch.setenv("T3CODE_THREAD_ID", "me")
    assert "already paused, since" in run("pause") and read_pause(path) == first
    assert run("resume").startswith("Resumed ") and "isn't paused" in run("resume")
    run("pause")
    assert read_pause(path)["by"] == "by another T3 thread"
    run("resume")
    save_state(lead_file(path), {"thread": "me"})
    run("pause")
    assert read_pause(path)["by"] == "by the lead"
    pause_file(path).write_text("{")
    assert "can't be read" in run("pause")
    run("resume")
    lead_file(path).write_text("{")
    run("pause")
    assert json.loads(pause_file(path).read_text())["by"] == "by another T3 thread"


def test_a_missing_merge_request_leaves_a_held_no_in_ready(rig):  # noqa: F811
    build(rig)
    hold(rig)
    to(rig, "1", "ready")
    request: MergeRequest = rig.board.requests.pop("issue-1")
    nothing_starts(rig)
    assert states(rig) == {"1": "ready"} and request.state == "opened"
