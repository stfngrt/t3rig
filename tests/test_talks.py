"""A `talks` task holds a conversation: its thread stays open between question rounds."""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_scheduler import EXAMPLE, runner, speccing  # noqa: F401

from t3rig.boards import TrackerError
from t3rig.page import BoardServer, create_app
from t3rig.project import load_project
from t3rig.questions import FORM
from t3rig.scheduler import Scheduler, lead_file
from t3rig.snapshot import snapshot
from t3rig.state import database, save_state
from t3rig.t3 import T3Error

ASKED = "t3rig: card #1 is now in Needs answer: its agent asks questions. It asks 1 question. "
LEAD = ("lead", ASKED + "See `t3rig questions 1`. url")


@pytest.fixture
def talking(speccing):  # noqa: F811
    """A spec step, started, with a lead to tell."""
    save_state(lead_file(speccing.path), {"thread": "lead"})
    speccing.t3.put("lead", threadId="lead")
    speccing.tick()
    return speccing


def thread(runner):  # noqa: F811
    return runner.runs["1"]["thread"]


def turn(runner, text, status="completed"):  # noqa: F811
    """The agent's turn ends with this reply, and t3rig polls."""
    runner.t3.say(thread(runner), text)
    runner.t3.put("test", threadId=thread(runner), status=status)
    runner.tick()


def older(runner):  # noqa: F811
    """Its open round is from a t3rig that didn't keep the questions one by one."""
    with database(runner.path) as db:
        db.execute("DELETE FROM questions")


def rounds(runner, text):  # noqa: F811
    return [note for note in runner.board.notes["1"] if text in note]


def to(runner, state):  # noqa: F811
    rows = runner.board.rows
    rows["1"] = replace(rows["1"], state=state)


def test_a_question_round_waits_on_the_card(talking):
    board, t3 = talking.board, talking.t3
    turn(talking, "1. Blue? Yes: it matches.")
    for _ in range(3):
        (posted,) = rounds(talking, "1. Blue?")
        assert talking.runs["1"]["link"] in posted
        assert board.rows["1"].state == "blocked"
        assert t3.sent.count(LEAD) == 1 and not t3.archived and not t3.settled
        talking.tick()


def test_each_round_moves_the_card(talking):
    turn(talking, "1. Blue?")
    talking.t3.put("test", threadId=thread(talking), status="running")  # Answered in T3.
    talking.tick()
    assert talking.board.rows["1"].state == "running"
    turn(talking, "2. Dark?")
    assert len(rounds(talking, "2. Dark?")) == 1 and talking.board.rows["1"].state == "blocked"
    assert talking.t3.sent.count(LEAD) == 2


def test_rounds_are_told_apart_by_the_turn(talking):
    turn(talking, "1. Blue?")
    turn(talking, "1. Blue?")  # Answered in T3 and asked again, all between two polls.
    assert len(rounds(talking, "1. Blue?")) == 2


def test_an_answer_on_the_card_goes_to_the_same_thread(talking):
    board, t3 = talking.board, talking.t3
    attempt = talking.runs["1"]["attempt"]
    board.comment("1", "earlier remark")
    turn(talking, "1. Blue?")
    board.comment("1", "green please")
    to(talking, "ready")
    talking.tick()
    tid, text = t3.sent[-1]
    assert tid == thread(talking) and "green please" in text
    assert "earlier remark" not in text and "user comment" not in text
    assert len(t3.launched) == 1 and talking.runs["1"]["attempt"] == attempt
    assert board.rows["1"].state == "running"
    talking.tick()  # The thread still looks idle, with the old question last.
    assert len(rounds(talking, "1. Blue?")) == 1 and board.rows["1"].state == "running"
    assert [tid for tid, _ in t3.sent].count(thread(talking)) == 2  # The prompt and the answer.


def test_ready_without_a_comment_accepts_an_older_rounds_recommendations(talking):
    turn(talking, "1. Blue?")
    older(talking)
    to(talking, "ready")
    talking.tick()
    assert t3_said(talking) and "recommended answers" in t3_said(talking)
    turn(talking, "2. Dark?")
    older(talking)
    talking.t3.put("test", threadId=thread(talking), status="running")  # Answered in T3 too.
    sent = talking.t3.sent.copy()
    to(talking, "ready")
    talking.tick()
    (told,) = talking.t3.sent[len(sent) :]
    assert told[0] == "lead" and "were answered in T3" in told[1]
    assert talking.board.rows["1"].state == "running"


def t3_said(runner):  # noqa: F811
    tid, text = runner.t3.sent[-1]
    return text if tid == thread(runner) else ""


def test_done_after_two_rounds_writes_the_spec(talking):
    board, t3 = talking.board, talking.t3
    turn(talking, "1. Blue?")
    board.comment("1", "Yes")
    to(talking, "ready")
    talking.tick()
    turn(talking, "2. Dark?")
    board.comment("1", "Yes")
    to(talking, "ready")
    talking.tick()
    turn(talking, "## Intent\nDark blue\nT3RIG DONE")
    assert board.rows["1"].body.startswith("## Intent\nDark blue")
    assert board.rows["1"].state == "review" and t3.settled and not t3.archived
    talking.tick()
    assert len(t3.launched) == 2 and "challenge" in t3.launched[-1]["title"]
    assert [r["task"] for r in talking.history.read()] == ["spec"]


def test_a_restart_carries_on(talking):
    turn(talking, "1. Blue?")
    again = Scheduler(talking.project, talking.board, talking.t3, talking.path)
    again.tick()
    assert len(rounds(again, "1. Blue?")) == 1
    again.board.comment("1", "green please")
    to(again, "ready")
    again.tick()
    assert again.board.rows["1"].state == "running" and "green please" in again.t3.sent[-1][1]


def test_a_waiting_conversation_frees_its_slot(talking):
    rows = talking.board.rows
    rows["2"] = replace(rows["1"], id="2", state="ready")
    turn(talking, "1. Blue?")
    talking.t3.threads[0]["status"] = "running"  # #2's thread, at work.
    talking.tick()
    assert rows["2"].state == "running" and len(talking.t3.launched) == 2
    talking.board.comment("1", "green please")
    to(talking, "ready")
    talking.tick()
    assert rows["1"].state == "running" and "green please" in talking.t3.sent[-1][1]


@pytest.mark.parametrize("state", ["closed", "done", None])
def test_stopping_a_waiting_conversation(talking, state):
    turn(talking, "1. Blue?")
    tid = thread(talking)
    if state == "closed":
        talking.board.rows.clear()
        talking.tick()
    else:
        to(talking, state)
    talking.tick()
    assert not talking.runs and talking.t3.settled[0]["threadId"] == tid


@pytest.mark.parametrize(("text", "status"), [("1. Blue?", "failed"), ("", "completed")])
def test_a_failed_or_empty_turn_blocks(talking, text, status):
    turn(talking, text, status)
    assert talking.board.rows["1"].state == "blocked" and not talking.runs


def test_a_turn_that_ends_while_its_own_work_still_runs_isnt_a_question(talking):
    """T3 calls the thread `waiting` instead of `completed` until that work ends."""
    turn(talking, "The tests are running. I'll report when they end.", "waiting")
    assert talking.board.rows["1"].state == "running" and not rounds(talking, "question round")
    turn(talking, "1. Blue?")
    assert talking.board.rows["1"].state == "blocked"
    assert len(rounds(talking, "question round")) == 1


def test_other_tasks_still_need_an_ending_line(runner):  # noqa: F811
    runner.tick()
    turn(runner, "1. Blue?")
    assert runner.board.rows["1"].state == "blocked" and not runner.runs


def test_a_failed_post_is_finished_once(talking):
    board, t3 = talking.board, talking.t3
    board.fail = True
    with pytest.raises(TrackerError):
        turn(talking, "1. Blue?")
    board.fail = False
    talking.tick()
    talking.tick()
    assert len(rounds(talking, "1. Blue?")) == 1 and board.rows["1"].state == "blocked"
    assert t3.sent.count(LEAD) == 1

    send = t3.send

    def offline(tid, message):
        raise T3Error("offline")

    t3.send = offline
    board.comment("1", "green please")
    to(talking, "ready")
    with pytest.raises(T3Error):
        talking.tick()
    t3.send = send
    board.fail = True
    with pytest.raises(TrackerError):
        talking.tick()  # Sent, but the card can't move.
    board.fail = False
    talking.tick()
    talking.tick()
    assert sum("green please" in text for _, text in t3.sent) == 1
    assert board.rows["1"].state == "running"


ASKS = "end your turn with them and none of these lines"


def test_a_talks_prompt_says_how_to_ask(talking):
    told = talking.t3.sent[0][1]
    assert ASKS in told and FORM in told and "2 to 4 choices" in told


def test_other_prompts_are_unchanged(runner):  # noqa: F811
    runner.tick()
    assert ASKS not in runner.t3.sent[-1][1]


def test_the_pages_show_a_waiting_conversation(talking):
    turn(talking, "1. Blue?")
    older(talking)
    server = BoardServer(talking, 30)
    server.refresh()
    link = talking.runs["1"]["link"]
    (shown,) = [c for col in snapshot(talking)["columns"] for c in col["cards"]]
    assert shown["talking"] and not shown["to_approve"] and "approve" not in shown["need"]
    assert link in server.fragment("board") and link in server.fragment("needs")
    client = TestClient(create_app(server), base_url="http://127.0.0.1", headers={"X-T3rig": "1"})
    assert client.post("/api/cards/1/move", json={"from": "blocked", "to": "ready"}).is_success
    talking.tick()  # Dragged to Ready on the page: an answer too.
    assert talking.board.rows["1"].state == "running" and "recommended" in talking.t3.sent[-1][1]


def test_talks_must_be_true_or_false(tmp_path):
    path = tmp_path / "tasks.yaml"
    path.write_text(EXAMPLE.read_text().replace("waits: true", "talks: maybe"))
    with pytest.raises(Exception, match="true or false"):
        load_project(path)
