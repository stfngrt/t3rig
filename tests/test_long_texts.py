"""T3 takes a limited number of characters in one message. No card gets stuck on that."""

from dataclasses import replace

import pytest
from test_merge_requests import build, reply, rig, worktree  # noqa: F401
from test_scheduler import runner, speccing  # noqa: F401
from test_talks import rounds, talking, thread, to, turn  # noqa: F401

from t3rig.boards import BoardConfig, Card
from t3rig.scheduler import lead_file
from t3rig.services import TRACKERS
from t3rig.state import save_state
from t3rig.t3 import T3Error
from t3rig.threads import MAX_MESSAGE, MemoryT3, cut, length

WHY = "t3rig: card #1 is now in Needs answer: a text for its agent is too long for T3. url"


def lead(runner):  # noqa: F811
    save_state(lead_file(runner.path), {"thread": "lead"})
    runner.t3.put("lead", threadId="lead")


def link(runner, index):  # noqa: F811
    return f"url#note_{runner.board.comments('1')[index][0]}"


def test_length_is_counted_as_t3_does():
    assert length("aü—") == 3 and length("😀") == 2
    assert cut("a😀b", 2) == "a" and cut("a😀b", 3) == "a😀"


def test_the_test_t3_refuses_what_t3_does():
    t3 = MemoryT3()
    t3.put("x", threadId="x")
    t3.send("x", "a" * MAX_MESSAGE)
    with pytest.raises(T3Error, match="120000"):
        t3.send("x", "😀" * (MAX_MESSAGE // 2) + "a")


def test_older_comments_make_room_for_the_newest(runner):  # noqa: F811
    body = "Requirements " + "d" * 20_000
    rows, notes = runner.board.rows, runner.board.notes
    rows["1"] = replace(rows["1"], body=body)
    old = [f"t3rig · review · round {n}\n" + f"{n}" * 12_000 for n in range(9)]
    new = ["t3rig · review · round 9\n" + "f" * 12_000, "my answer " + "😀" * 3000]
    notes["1"] = [*old, *new]
    runner.tick()
    ((_, text),) = runner.t3.sent
    assert length(text) <= MAX_MESSAGE and rows["1"].state == "running"
    assert body in text and "\n\n".join(new) in text
    # The oldest are shortened and linked, and the others are whole.
    assert old[0] not in text and old[8] in text and old[0][:900] in text
    assert f"[Shortened by t3rig. The whole comment: {link(runner, 0)}]" in text
    assert "read only that comment" in text and "Left out" not in text


def test_the_oldest_comments_are_left_out_last(runner):  # noqa: F811
    lead(runner)
    runner.board.notes["1"] = [f"{n:03} " + "x" * 1500 for n in range(130)]
    runner.tick()
    text = next(text for tid, text in runner.t3.sent if tid != "lead")
    assert length(text) <= MAX_MESSAGE
    assert f"[Left out by t3rig: {link(runner, 0)}]" in text and "000 x" not in text
    assert "128 x" in text and runner.board.notes["1"][129] in text
    # The lead still hears of a comment that no agent was sent.
    ids = [i for i, _ in runner.board.comments("1")]
    assert ids[0] not in runner.given and ids[129] in runner.given


def test_what_fits_is_sent_as_it_is(runner):  # noqa: F811
    notes = runner.board.notes["1"] = ["one", "t3rig · review · round 1\n\ntwo", "three"]
    runner.tick()
    assert runner.t3.sent[0][1].endswith("url\nTitle\nRequirements\n\n" + "\n\n".join(notes))


@pytest.mark.parametrize("what", ["description", "card's comments"])
def test_a_card_that_never_fits_says_why(runner, what):  # noqa: F811
    lead(runner)
    rows, long = runner.board.rows, "d" * MAX_MESSAGE
    if what == "description":
        rows["1"] = replace(rows["1"], body=long)
    else:
        runner.board.notes["1"] = [long]
    runner.tick()
    assert rows["1"].state == "blocked" and not runner.runs
    said = runner.board.notes["1"][-1]
    assert said.startswith("t3rig: the message for ") and f"the {what} 120,000," in said
    assert f"Shorten the {what}, then move this card to" in said
    assert len(runner.t3.archived) == 1 and not runner.t3.settled  # It never got its task.
    assert runner.t3.sent == [("lead", WHY)] and not runner.given


def test_long_comments_on_a_merge_request_are_named_as_such(rig):  # noqa: F811
    build(rig)
    rig.board.mr_notes["1"] = [(n, "x" * 11_000) for n in range(10, 22)]
    rig.board.rows["1"] = replace(rig.board.rows["1"], state="ready")
    rig.tick()
    assert rig.board.rows["1"].state == "blocked"
    said, where = rig.board.notes["1"][-1], "the comments on the merge request "
    where += "https://gitlab.example/mr/1"
    assert f"left out: {where} 132,000, " in said
    assert f"Shorten {where}, then move this card to Ready." in said


def test_long_results_of_child_cards_are_named_as_such(rig):  # noqa: F811
    rows = rig.board.rows
    rows["1"] = replace(rows["1"], labels=frozenset({"workflow::plan"}))
    rows["2"] = replace(rows["1"], id="2", state="blocked")
    worktree(rig)
    rig.tick()
    reply(rig, "T3RIG WAIT #2")
    rig.board.notes["2"] = ["x" * MAX_MESSAGE]
    rows["2"] = replace(rows["2"], state="done")
    rig.tick()
    assert rows["1"].state == "blocked"
    assert "Shorten the results of the cards it waited for, then" in rig.board.notes["1"][-1]


def test_answers_that_are_too_long_wait_with_the_conversation_open(talking):  # noqa: F811
    board, t3 = talking.board, talking.t3
    turn(talking, "1. Blue?")
    tid, sent = thread(talking), len(t3.sent)
    board.comment("1", "short answer")
    board.comment("1", "x" * MAX_MESSAGE)
    to(talking, "ready")
    for _ in range(3):
        talking.tick()
        assert board.rows["1"].state == "blocked" and thread(talking) == tid
        assert len(rounds(talking, "weren't sent")) == 1
    assert t3.sent[sent:] == [("lead", WHY)] and not t3.settled and not t3.archived
    first = 1000 * int.from_bytes(b"1")
    assert first + len(board.notes["1"]) - 2 not in talking.given
    index = board.notes["1"].index("x" * MAX_MESSAGE)
    board.notes["1"][index] = "shorter"
    to(talking, "ready")
    talking.tick()
    assert t3.sent[-1][0] == tid and t3.sent[-1][1].endswith("\n\nshort answer\n\nshorter")
    assert board.rows["1"].state == "running"


def test_a_reply_in_t3_answers_when_the_card_is_too_long(talking):  # noqa: F811
    turn(talking, "1. Blue?")
    talking.board.comment("1", "x" * MAX_MESSAGE)
    to(talking, "ready")
    talking.tick()
    talking.t3.put("test", threadId=thread(talking), status="running")  # Answered in T3.
    talking.tick()
    assert talking.board.rows["1"].state == "running"
    turn(talking, "2. Dark?")
    assert len(rounds(talking, "2. Dark?")) == 1


def test_a_comment_has_a_link():
    card = Card("1", "", "", "http://b/1", frozenset(), None)
    links = {
        kind: TRACKERS[kind].connect(BoardConfig(kind, "a/b", {})).comment_url(card, 7)
        for kind in TRACKERS
    }
    assert links == {"gitlab": "http://b/1#note_7", "github": "http://b/1#issuecomment-7"}
