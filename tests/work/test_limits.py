"""An agent that Claude's usage limit stopped goes on by itself, in its thread, after the reset."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from t3rig.pages.page import BoardServer
from t3rig.pages.snapshot import snapshot
from t3rig.store.state import save_state
from t3rig.t3.t3 import T3Error
from t3rig.work.limits import goes_on_at
from t3rig.work.pause import pause, resume
from t3rig.work.scheduler import lead_file
from tests.work.test_lead import WAKE
from tests.work.test_pause import at_work, go_on, hold, to_agents
from tests.work.test_places import note, to
from tests.work.test_scheduler import again, runner, speccing, to_lead  # noqa: F401
from tests.work.test_talks import rounds, talking, thread, turn  # noqa: F401

LIMIT = "You've hit your 5-hour limit · resets 1:20am (Europe/Berlin) · out of usage credits"
ENDED = datetime(2026, 12, 27, 22, 48, 1, tzinfo=UTC)  # 23:48 in Berlin.
RESET = datetime(2026, 12, 28, 0, 20, tzinfo=UTC)
GOES_ON = RESET + timedelta(minutes=2)


# Reading the time.


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("resets 1:20am (Europe/Berlin) · out of usage credits", GOES_ON),
        ("resets 11:50pm (Europe/Berlin)", datetime(2026, 12, 27, 22, 52, tzinfo=UTC)),
        ("resets 3pm (America/New_York)", datetime(2026, 12, 28, 20, 2, tzinfo=UTC)),
        ("resets 12am (UTC)", datetime(2026, 12, 28, 0, 2, tzinfo=UTC)),
        ("resets 12pm (UTC)", datetime(2026, 12, 28, 12, 2, tzinfo=UTC)),
        ("resets 1:20\u202fam (Europe/Berlin)", GOES_ON),
        ("resets Dec 30, 3pm (Europe/Berlin)", datetime(2026, 12, 30, 14, 2, tzinfo=UTC)),
        ("resets Jan 2 at 3:30pm (UTC)", datetime(2027, 1, 2, 15, 32, tzinfo=UTC)),
        ("resets Jan 2, 2027, 3pm (UTC)", datetime(2027, 1, 2, 15, 2, tzinfo=UTC)),
        # The minute it stopped in: that reset is now, not tomorrow.
        ("resets 11:48pm (Europe/Berlin)", datetime(2026, 12, 27, 22, 50, tzinfo=UTC)),
    ],
)
def test_the_reset_time(said, expected):
    assert goes_on_at(f"You've hit your weekly limit · {said}", ENDED) == expected


@pytest.mark.parametrize(
    "said",
    [
        "",
        " · resets soon",
        " · resets 3pm",  # In which time zone?
        " · resets 3pm (Mars/Base)",
        " · resets 3pm (../etc)",
        " · resets 25:00pm (UTC)",
        " · resets Feb 30, 3pm (UTC)",
        " · resets Monday, 3pm (UTC)",  # Never only the hour of it.
        " · resets Dec 20, 3pm (UTC)",  # Long past, and not next year's either.
    ],
)
def test_a_time_that_cant_be_read(said):
    assert goes_on_at(f"You've hit your limit{said}", ENDED) == ENDED + timedelta(minutes=30)
    # Only a person can raise a monthly one, so nobody should wait for it.
    assert goes_on_at(f"You've hit your monthly spend limit{said}", ENDED) is None


def test_a_monthly_limit_with_a_time_is_waited_for():
    said = "You've hit your monthly limit · resets Jan 1, 1am (UTC)"
    assert goes_on_at(said, ENDED) == datetime(2027, 1, 1, 1, 2, tzinfo=UTC)


@pytest.mark.parametrize("said", ["", "API Error: 500", "You've hit your stride", f"> {LIMIT}"])
def test_another_failure_is_no_limit(said):
    assert goes_on_at(said, ENDED) is None


# On the board.


def claude(r):
    tasks = {name: replace(t, provider="claude-code") for name, t in r.project.tasks.items()}
    r.project = replace(r.project, tasks=tasks)
    r.t3.provider = "claudeAgent"


def at(r, moment):
    r.moment = moment
    r.clock = lambda: r.moment


def stop(r, text=LIMIT, ended=ENDED, status="failed"):
    """The agent's run ends like this, and t3rig polls a little later."""
    r.t3.say(thread(r), text)
    fields = {"updatedAt": ended.isoformat().replace("+00:00", "Z")} if ended else {}
    r.t3.put("t", threadId=thread(r), status=status, activeRunId=None, **fields)
    at(r, (ended or ENDED) + timedelta(seconds=30))
    r.tick()


@pytest.fixture
def limited(runner):  # noqa: F811
    """The first step was stopped by the limit."""
    claude(runner)
    save_state(lead_file(runner.path), {"thread": "lead"})
    runner.t3.put("lead", threadId="lead")
    runner.tick()
    stop(runner)
    return runner


def waits(r, count=1):
    """The card stays where it is, and its agent has got only this many messages."""
    r.tick()
    assert r.board.rows["1"].state == "running" and "thread" in r.runs["1"]
    assert len(to_agents(r)) == count and len(r.t3.launched) == 1


@pytest.mark.parametrize("restarts", [False, True])
def test_it_goes_on_in_the_same_thread_after_the_reset(limited, restarts):
    notes, mail = list(limited.board.notes["1"]), to_lead(limited)
    for moment in (ENDED, RESET, GOES_ON - timedelta(seconds=1)):
        at(limited, moment)
        waits(limited)
        limited = again(limited) if restarts else limited
    at(limited, GOES_ON)
    for _ in range(3):  # The thread still looks as before, with the old message last.
        waits(limited, 2)
        limited = again(limited) if restarts else limited
    tid, text = to_agents(limited)[-1]
    assert tid == thread(limited) and "usage limit" in text and len(text) < 300
    assert limited.board.notes["1"] == notes and to_lead(limited) == mail
    stop(limited, "patched\nT3RIG DONE", GOES_ON + timedelta(minutes=5), "completed")
    assert limited.board.rows["1"].state == "review"
    assert [r["result"] for r in limited.history.read()] == ["done"]


def test_a_reset_that_passed_while_t3rig_was_off(limited):
    limited.runs["1"].pop("limit")  # It never saw the limit before.
    limited.runs["1"].pop("before")
    limited.save()
    at(limited, GOES_ON + timedelta(hours=6))
    limited.tick()
    waits(limited, 2)


def test_without_the_time_it_ended_now_counts(runner):  # noqa: F811
    claude(runner)
    runner.tick()
    stop(runner, ended=None)
    at(runner, GOES_ON - timedelta(seconds=1))
    waits(runner)
    at(runner, GOES_ON)
    waits(runner, 2)


def test_a_second_limit_is_waited_for_too(limited):
    at(limited, GOES_ON)
    waits(limited, 2)
    ended = GOES_ON + timedelta(minutes=1)
    stop(limited, "You've hit your weekly limit", ended)
    at(limited, ended + timedelta(minutes=29))
    waits(limited, 2)
    at(limited, ended + timedelta(minutes=30))
    waits(limited, 3)


def test_nothing_is_sent_during_a_pause(limited):
    hold(limited)
    assert note(limited, "1") == "Goes on after resume"
    server = BoardServer(limited, 30)
    assert "No agent is working on a card" in server.fragment("pause")
    at(limited, GOES_ON)
    waits(limited)
    assert resume(limited.path)
    waits(limited, 2)


def test_a_limit_during_a_pause(runner):  # noqa: F811
    claude(runner)
    runner.tick()
    hold(runner)
    stop(runner)
    waits(runner)
    at(runner, GOES_ON)
    waits(runner)
    go_on(runner)
    waits(runner, 2)


@pytest.mark.parametrize("state", [None, "done", "ready"])
def test_a_card_moved_away_ends_the_wait(limited, state):
    to(limited, "1", state)
    pause(limited.path, "from the board page")  # So that Ready doesn't start it again at once.
    limited.tick()
    assert not limited.runs and limited.t3.settled
    at(limited, GOES_ON)
    limited.tick()
    assert len(to_agents(limited)) == 1


def test_a_closed_card_ends_the_wait(limited):
    del limited.board.rows["1"]
    limited.tick()
    limited.tick()
    assert not limited.runs and limited.t3.settled


@pytest.mark.parametrize(
    ("text", "status", "provider"),
    [
        ("API Error: 500", "failed", "claude-code"),
        (
            "You've hit your monthly spend limit · /usage-credits to raise it",
            "failed",
            "claude-code",
        ),
        (LIMIT, "completed", "claude-code"),
        (LIMIT, "failed", "codex"),
    ],
)
def test_other_failures_need_an_answer(runner, text, status, provider):  # noqa: F811
    if provider == "claude-code":
        claude(runner)
    runner.tick()
    stop(runner, text, status=status)
    assert runner.board.rows["1"].state == "blocked" and not runner.runs


def test_someone_who_goes_on_in_t3_ends_the_wait(limited):
    limited.t3.say(thread(limited), "go on", role="user", run_id="run:theirs")
    limited.t3.put("t", threadId=thread(limited), status="running", pendingRequestCount=1)
    limited.tick()
    assert "limit" not in limited.runs["1"] and "1" in limited.asking
    limited.t3.put("t", threadId=thread(limited), pendingRequestCount=0)
    at(limited, GOES_ON)
    waits(limited)
    limited.t3.put("t", threadId=thread(limited), status="running")
    assert limited.working() == ["1"]
    stop(limited, "patched\nT3RIG DONE", GOES_ON, "completed")
    assert limited.board.rows["1"].state == "review" and len(to_agents(limited)) == 1


@pytest.mark.parametrize("arrived", [True, False])
def test_a_message_that_timed_out_is_sent_again_only_if_it_didnt_arrive(
    limited, monkeypatch, arrived
):
    tid, send = thread(limited), limited.t3.send

    def lost(to, text):
        if arrived:
            send(to, text)
            limited.t3.say(to, text, role="user")
            limited.t3.put("t", threadId=to, status="running")
        raise T3Error("timed out")

    at(limited, GOES_ON)
    with monkeypatch.context() as patch:
        patch.setattr(limited.t3, "send", lost)
        with pytest.raises(T3Error):
            limited.tick()
    limited = again(limited)
    waits(limited, 2)
    waits(limited, 2)
    assert to_agents(limited)[-1][0] == tid


@pytest.mark.parametrize("ready", [False, True])
def test_a_conversation_answered_in_t3(talking, ready):  # noqa: F811
    claude(talking)
    turn(talking, "1. Blue?")
    assert talking.board.rows["1"].state == "blocked"
    if ready:  # Its card was moved too, without a comment.
        to(talking, "1", "ready")
    stop(talking)
    waits(talking)
    assert talking.at_work() == {"1"}
    at(talking, GOES_ON)
    waits(talking, 2)
    stop(talking, "2. Dark?", GOES_ON, "completed")
    assert len(rounds(talking, "2. Dark?")) == 1


# What people see.


def test_it_keeps_its_place_but_isnt_at_work(limited):
    rows = limited.board.rows
    rows["2"] = replace(rows["1"], id="2", state="ready")
    waits(limited)
    assert rows["2"].state == "ready"
    assert limited.taken() == {"1"} and limited.working() == []


def test_the_lead_isnt_woken_again_for_it(limited):
    limited.project = replace(limited.project, wake_lead=30)
    for passed in range(0, 24 * 60, 10):
        limited.t3.put("lead", threadId="lead")
        limited.runs["1"]["limit"] = (ENDED + timedelta(days=9)).isoformat()
        at(limited, ENDED + timedelta(minutes=passed))
        limited.tick()
    assert to_lead(limited).count(WAKE) == 1


def test_the_board_says_when_it_goes_on(limited):
    here = GOES_ON.astimezone()
    assert note(limited, "1") == f"Goes on at {here:%H:%M}, after the usage limit"
    far = ENDED + timedelta(days=3)
    limited.runs["1"]["limit"] = far.isoformat()
    here = far.astimezone()
    said = f"Goes on {here.day} {here:%B} at {here:%H:%M}, after the usage limit"
    assert note(limited, "1") == said
    at_work(limited, "run:theirs")
    limited.tick()
    assert note(limited, "1") == ""


def test_a_card_in_two_columns_promises_nothing(limited):
    rows = limited.board.rows
    rows["1"] = replace(rows["1"], state=None, conflict=("In progress", "Done"))
    at(limited, GOES_ON)
    limited.tick()
    (card,) = snapshot(limited)["columns"][0]["cards"]
    assert card["starts"] == "" and len(to_agents(limited)) == 1
