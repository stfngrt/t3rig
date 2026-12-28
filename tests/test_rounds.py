"""A card goes back to a step in that step's own thread, and a check in `check_once` runs once."""

import json
import shutil
from dataclasses import replace

import pytest
from test_merge_requests import build, push_fix, replace_scheduler, reply, reviewing, rig, to_lead  # noqa: F401
from test_page import steps
from test_places import states, to
from test_scheduler import again as restarted
from test_scheduler import led, runner  # noqa: F401
from test_scheduler import reply as say

from t3rig.boards import TrackerError
from t3rig.pause import pause, resume
from t3rig.t3 import T3Error
from t3rig.threads import MAX_MESSAGE

NOT_AGAIN = "**Not checked again:**"


def once(r, *names, steps=("ready-check", "implement", "review"), rounds=2):  # noqa: F811
    """These checks run only once. `try-it` is a second check."""
    tasks = r.project.tasks
    tasks = tasks | {"try-it": replace(tasks["review"], name="try-it")}
    flow = replace(
        r.project.workflows["change"], steps=steps, check_once=names, max_review_rounds=rounds
    )
    r.project = replace(r.project, tasks=tasks, workflows=r.project.workflows | {"change": flow})
    return r


@pytest.fixture
def one(rig):  # noqa: F811
    """One review, as in this repository."""
    return once(rig, "review")


@pytest.fixture
def careful(rig):  # noqa: F811
    return once(rig, "review", "try-it", steps=("ready-check", "implement", "review", "try-it"))


def tasks_run(r):
    return [(x["task"], x["round"], x["result"]) for x in r.history.read()]


def to_agents(r):
    return [message for message in r.t3.sent if message[0] != "lead"]


def reviewed(r, result="T3RIG CHANGES", restart=False):
    """The card is built, and its review ends with this."""
    reviewing(r)
    if restart:
        r = replace_scheduler(r)
    reply(r, f"It breaks on empty input.\n{result}")
    return r


def builder(r):
    return r.runs["1"]["threads"]["1"]["thread"]


# One check.


@pytest.mark.parametrize("restart", [False, True])
def test_a_finding_leads_to_one_fix_and_then_approve(one, restart):
    r = reviewed(one, restart=restart)
    assert states(r) == {"1": "running"}
    if restart:
        r = replace_scheduler(r)
    r.tick()
    push_fix(r)
    reply(r, "Fixed: it checks the length.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}
    assert [x[:2] for x in tasks_run(r)] == [
        ("ready-check", 1),
        ("implement", 1),
        ("review", 1),
        ("implement", 2),
    ]
    assert f"{NOT_AGAIN} the builder changed something after review ran" in r.board.notes["1"][-1]
    assert to_lead(r)[-1] == (
        "t3rig: card #1 is now in Approve with fixes that weren't checked again, "
        "at its merge request https://gitlab.example/mr/1. url"
    )


def test_a_pass_is_as_before(one):
    build(one)
    assert states(one) == {"1": "approve"} and NOT_AGAIN not in one.board.notes["1"][-1]
    assert "weren't checked" not in to_lead(one)[-1]


def test_without_the_setting_the_review_runs_again(rig):  # noqa: F811
    r = reviewed(rig)
    r.tick()
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    assert states(r) == {"1": "review"}
    reply(r, "Still wrong.\nT3RIG CHANGES")
    assert states(r) == {"1": "blocked"} and "Review limit reached" in r.board.notes["1"][-1]


def test_a_check_that_runs_once_reaches_no_limit(rig):  # noqa: F811
    r = reviewed(once(rig, "review", rounds=1))
    assert states(r) == {"1": "running"}


def test_its_findings_leave_the_other_checks_their_rounds(rig):  # noqa: F811
    r = once(rig, "review", steps=("ready-check", "implement", "review", "try-it"), rounds=2)
    r = reviewed(r)
    for result, state in [("CHANGES", "running"), ("CHANGES", "blocked")]:
        reply(r, "Fixed.\nT3RIG DONE")
        r.tick()
        assert "try-it" in r.t3.launched[-1]["title"]
        reply(r, f"Try again.\nT3RIG {result}")
        assert states(r) == {"1": state}


def test_checks_share_their_rounds(rig):  # noqa: F811
    """`max_review_rounds` counts the findings of all checks together."""
    r = once(rig, steps=("ready-check", "implement", "review", "try-it"), rounds=2)
    r = reviewed(r)
    reply(r, "Fixed.\nT3RIG DONE")
    reply(r, "Fine now.\nT3RIG DONE")
    r.tick()
    assert "try-it" in r.t3.launched[-1]["title"]
    reply(r, "The button does nothing.\nT3RIG CHANGES")
    assert states(r) == {"1": "blocked"} and "Review limit reached" in r.board.notes["1"][-1]


def test_the_next_check_still_runs_after_the_fix(careful):
    r = reviewed(careful)
    reply(r, "Fixed.\nT3RIG DONE")
    r.tick()
    assert states(r) == {"1": "review"} and "try-it" in r.t3.launched[-1]["title"]
    reply(r, "The button does nothing.\nT3RIG CHANGES")
    push_fix(r)
    reply(r, "Fixed too.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}
    assert "after review and try-it ran" in r.board.notes["1"][-1]


def test_a_later_check_that_passes_doesnt_hide_that_the_fix_wasnt_reviewed(careful):
    r = reviewed(careful)
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    reply(r, "Works.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}
    assert "after review ran" in r.board.notes["1"][-1]


@pytest.mark.parametrize("problem", [{"behind": True}, {"conflict": True}, {"pipeline": "failed"}])
def test_a_fix_for_the_merge_request_goes_straight_back_to_approve(careful, problem):
    r = reviewed(careful, "T3RIG DONE")
    reply(r, "Works.\nT3RIG DONE")
    assert states(r) == {"1": "approve"} and NOT_AGAIN not in r.board.notes["1"][-1]
    r.board.requests["issue-1"] = replace(r.board.requests["issue-1"], **problem)
    r.tick()
    r.t3.put("t", threadId=r.runs["1"]["thread"], status="running")
    r.tick()
    assert states(r) == {"1": "running"} and steps(r, "running") == [("implement", "current")]
    push_fix(r, pipeline=None)
    reply(r, "Fixed.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}
    said = r.board.notes["1"][-1]
    assert "after a fix, because" in said and "after review and try-it ran" in said
    assert "with fixes that weren't checked again" in to_lead(r)[-1]


def test_unchecked_fixes_are_still_named_after_a_conflict_until_the_review_runs_again(one):
    r = reviewed(one)
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    r.board.requests["issue-1"] = replace(r.board.requests["issue-1"], conflict=True)
    r.tick()
    push_fix(r)
    reply(r, "Resolved.\nT3RIG DONE")
    assert states(r) == {"1": "approve"} and NOT_AGAIN in r.board.notes["1"][-1]
    # After a no, the work is new, so the review runs once again.
    to(r, "1", "ready")
    r.tick()
    push_fix(r)
    reply(r, "Renamed.\nT3RIG DONE")
    r.tick()
    assert states(r) == {"1": "review"} and "review" in r.t3.launched[-1]["title"]
    reply(r, "Fine.\nT3RIG DONE")
    assert states(r) == {"1": "approve"} and NOT_AGAIN not in r.board.notes["1"][-1]
    assert "weren't checked" not in to_lead(r)[-1]


def test_every_check_runs_again_after_a_no(careful):
    r = reviewed(careful, "T3RIG DONE")
    reply(r, "Works.\nT3RIG DONE")
    to(r, "1", "ready")
    r.tick()
    push_fix(r)
    for text in ("Renamed.", "Fine.", "Works."):
        assert states(r)["1"] in {"running", "review"}
        reply(r, f"{text}\nT3RIG DONE")
    assert states(r) == {"1": "approve"}
    assert [x[0] for x in tasks_run(r)][-3:] == ["implement", "review", "try-it"]


def test_the_page_leaves_out_a_check_that_wont_run_again(one):
    r = reviewed(one)
    assert steps(r, "running")[2:] == [("review", "changes"), ("implement", "next")]


def test_without_merge_requests_done_says_so_too(one):
    one.project = replace(one.project, merge_requests=False)
    r = reviewed(one)
    reply(r, "Fixed.\nT3RIG DONE")
    assert states(r) == {"1": "done"} and NOT_AGAIN in r.board.notes["1"][-1]
    assert "in Done with fixes that weren't checked again. url" in to_lead(r)[-1]


# The same thread.


def test_findings_a_conflict_and_a_no_go_to_the_builders_thread_with_only_whats_new(one):
    (one.main / "AGENTS.md").write_text("Rules of the house.")
    r = reviewed(one)
    tid = builder(r)
    assert not any(t["threadId"] == tid for t in r.t3.threads)  # Settled until it's needed.
    r.board.comment("1", "use tabs")
    r.tick()
    thread, text = to_agents(r)[-1]
    assert thread == tid and text.startswith("Back to implement for #1 ")
    assert "It breaks on empty input." in text and "use tabs" in text
    assert "review sent the card back" in text and "T3RIG DONE (task fulfilled)" in text
    assert "push the branch issue-1" in text and "send it back" not in text
    for old in ("Rules of the house", "Build it.", "Requirements", "user comment", "Built."):
        assert old not in text
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")

    r.board.requests["issue-1"] = replace(r.board.requests["issue-1"], conflict=True)
    r.tick()
    thread, text = to_agents(r)[-1]
    assert thread == tid and "it has a conflict" in text
    assert "empty input" not in text and "use tabs" not in text and "Fixed." not in text
    push_fix(r)
    reply(r, "Resolved.\nT3RIG DONE")

    r.board.mr_notes["1"] = [(11, "Rename the flag")]
    to(r, "1", "ready")
    r = replace_scheduler(r)
    r.tick()
    thread, text = to_agents(r)[-1]
    assert thread == tid and "Rename the flag" in text and "said no" in text
    assert "it has a conflict" not in text
    assert sum("implement" in x["title"] for x in r.t3.launched) == 1


def test_a_check_never_goes_on_in_its_old_thread(rig):  # noqa: F811
    r = reviewed(rig)
    reply(r, "Fixed.\nT3RIG DONE")
    r.tick()
    threads = [tid for tid, text in to_agents(r) if text.startswith("Task review")]
    assert len(set(threads)) == 2


def rules_file(r):
    (r.main / "AGENTS.md").write_text("New rules of the house.")


def instructions(r):
    changed(instructions="Build it with care.")(r)


@pytest.mark.parametrize(
    ("change", "new"),
    [(rules_file, "New rules of the house."), (instructions, "Build it with care.")],
)
def test_changed_instructions_reach_the_thread_once(one, change, new):
    (one.main / "AGENTS.md").write_text("Rules of the house.")
    r = reviewed(one)
    tid = builder(r)
    change(r)
    r.tick()
    thread, text = to_agents(r)[-1]
    assert thread == tid and text.startswith("Back to implement") and new in text
    assert "have changed" in text and "still the same" not in text
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    r.board.requests["issue-1"] = replace(r.board.requests["issue-1"], conflict=True)
    r.tick()
    thread, text = to_agents(r)[-1]
    assert thread == tid and new not in text and "still the same" in text


def test_the_builder_hears_that_its_own_answers_can_be_among_the_comments(one):
    """They can't be told apart safely: all agents post from one account."""
    r = reviewed(one)
    r.board.mr_notes["1"] = [
        (11, "🤖 Claude, the reviewer of card 1\n\nIt breaks."),
        (12, "🤖 Claude, the builder of card 1\n\nFixed."),
    ]
    r.tick()
    text = to_agents(r)[-1][1]
    assert "It breaks." in text and "The builder's own answers can be among them" in text


def test_a_changed_description_is_new(one):
    r = reviewed(one)
    r.board.rows["1"] = replace(r.board.rows["1"], body="Other requirements")
    r.tick()
    assert "description now:\nTitle\nOther requirements" in to_agents(r)[-1][1]
    reply(r, "Fixed.\nT3RIG DONE")


def test_an_old_reply_is_never_taken_for_the_new_one(one):
    r = reviewed(one)
    for _ in range(3):
        r.tick()  # The thread still shows "Built.", completed.
    r = replace_scheduler(r)
    r.tick()
    assert states(r) == {"1": "running"} and [x[2] for x in tasks_run(r)][-1] == "changes"
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}
    assert [(x[0], x[1]) for x in tasks_run(r) if x[0] == "implement"] == [
        ("implement", 1),
        ("implement", 2),
    ]


def test_a_pause_holds_it_back(one):
    r = one
    reviewing(r)
    r.tick()
    pause(r.path, "by the lead")
    reply(r, "It breaks.\nT3RIG CHANGES")
    count = len(to_agents(r))
    for _ in range(2):
        r.tick()
    r = replace_scheduler(r)
    r.tick()
    assert len(to_agents(r)) == count
    resume(r.path)
    r.tick()
    assert to_agents(r)[-1][0] == builder(r) and "It breaks." in to_agents(r)[-1][1]


@pytest.mark.parametrize("restart", [False, True])
def test_a_message_that_wasnt_sent_is_sent_at_the_next_poll(one, monkeypatch, restart):
    r = reviewed(one)
    r.board.comment("1", "use tabs")
    count = len(to_agents(r))

    def offline(*_):
        raise T3Error("offline")

    with monkeypatch.context() as patch:
        patch.setattr(r.t3, "send", offline)
        for _ in range(2):
            with pytest.raises(T3Error):
                r.tick()
    if restart:
        r = replace_scheduler(r)
    r.tick()
    r.tick()
    assert len(to_agents(r)) == count + 1 and to_agents(r)[-1][0] == builder(r)
    assert "It breaks on empty input." in to_agents(r)[-1][1] and "use tabs" in to_agents(r)[-1][1]
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}


def lose_the_answer(r, monkeypatch):
    """The next message arrives, but t3rig gets an error."""
    send = r.t3.send

    def lost(tid, text):
        send(tid, text)
        r.t3.say(tid, text, role="user")
        r.t3.put("t", threadId=tid, status="running")
        raise T3Error("timed out")

    with monkeypatch.context() as patch:
        patch.setattr(r.t3, "send", lost)
        with pytest.raises(T3Error):
            r.tick()


def test_a_message_that_arrived_after_all_isnt_sent_twice(one, monkeypatch):
    r = reviewed(one)
    count = len(to_agents(r))
    lose_the_answer(r, monkeypatch)
    r = replace_scheduler(r)
    pause(r.path, "by the lead")
    r.tick()
    assert len(to_agents(r)) == count + 1 and r.working() == ["1"]
    assert "sending" not in r.runs["1"] and "brief" not in r.runs["1"]
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}


def test_a_card_taken_away_stops_an_agent_whose_message_seemed_lost(one, monkeypatch):
    r = reviewed(one)
    tid = builder(r)
    lose_the_answer(r, monkeypatch)
    to(r, "1", None)
    r.tick()
    assert not r.runs
    assert r.t3.settled[0]["threadId"] == tid and r.t3.settled[0]["status"] == "interrupted"


def test_a_message_thats_too_long_doesnt_archive_the_thread(one):
    r = reviewed(one)
    r.board.mr_notes["1"] = [(n, "x" * 11_000) for n in range(10, 22)]
    r.tick()
    assert states(r) == {"1": "blocked"} and not r.t3.archived
    assert "Shorten the comments on the merge request" in r.board.notes["1"][-1]
    assert "the description" not in r.board.notes["1"][-1]


def test_long_comments_are_shortened_in_its_thread_too(one):
    r = one
    reviewing(r)
    r.tick()
    for n in range(12):
        r.board.comment("1", f"{n} " + "x" * 12_000)
    reply(r, "It breaks.\nT3RIG CHANGES")
    r.tick()
    text = to_agents(r)[-1][1]
    assert text.startswith("Back to implement") and len(text) <= MAX_MESSAGE
    assert "Shortened by t3rig" in text and "It breaks." in text


# The fallback.


def archived(r):
    r.t3.archive(builder(r))


def deleted(r):
    r.t3.settled = [t for t in r.t3.settled if t["threadId"] != builder(r)]


def failed(r):
    r.t3._find(builder(r))["status"] = "failed"


def asking(r):
    r.t3._find(builder(r))["pendingRequestCount"] = 1


def other_mode_in_t3(r):
    r.t3._find(builder(r))["runtimeMode"] = "full-access"


def no_worktree(r):
    shutil.rmtree(r.main.parent / "wt-1")


def unknown(r):
    r.runs["1"]["threads"]["1"] = None  # An older t3rig built it.


def changed(**fields):
    def change(r):
        task = replace(r.project.tasks["implement"], **fields)
        r.project = replace(r.project, tasks=r.project.tasks | {"implement": task})

    return change


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (archived, "was archived"),
        (deleted, "was deleted"),
        (failed, "failed in its last run"),
        (asking, "waits for a person"),
        (no_worktree, "lost its worktree"),
        (unknown, "isn't in t3rig's records"),
        (other_mode_in_t3, "has another mode now"),
        (changed(model="gpt-6"), "had another model"),
        (changed(mode="auto"), "had another mode"),
        (changed(model="gpt-6", effort="high"), "had another model and effort"),
    ],
)
def test_a_thread_that_cant_go_on_is_replaced_and_the_card_says_why(one, change, why):
    r = reviewed(one)
    old = builder(r)
    change(r)
    r.save()
    project = r.project
    r = replace_scheduler(r)
    r.project = project
    r.tick()
    thread, text = to_agents(r)[-1]
    assert thread != old and text.startswith("Task implement for #1 ")
    for part in ("Build it.", "Requirements", "It breaks on empty input."):
        assert part in text
    r.t3.put("t", threadId=thread, status="running")
    r.tick()
    said = [n for n in r.board.notes["1"] if "new thread" in n]
    assert said == [
        f"t3rig: implement goes on in a new thread, because the last one {why}: "
        + r.runs["1"]["link"]
    ]
    assert states(r) == {"1": "running"} and builder(r) == thread


def test_a_lost_worktree_is_still_named_after_a_failed_launch(one, monkeypatch):
    """By then t3rig has made it again, so it no longer looks lost."""
    r = reviewed(one)
    old = builder(r)
    no_worktree(r)

    def offline(*_, **__):
        raise T3Error("offline")

    with monkeypatch.context() as patch:
        patch.setattr(r.t3, "launch", offline)
        with pytest.raises(T3Error):
            r.tick()
    assert (r.main.parent / "wt-1").exists()
    r = replace_scheduler(r)
    r.tick()
    thread, text = to_agents(r)[-1]
    assert thread != old and "What wasn't committed in it is lost" in text
    assert sum("lost its worktree" in n for n in r.board.notes["1"]) == 1
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    r.board.requests["issue-1"] = replace(r.board.requests["issue-1"], conflict=True)
    r.tick()
    assert to_agents(r)[-1][0] == thread and "is lost" not in to_agents(r)[-1][1]


def test_another_provider_gets_a_new_thread(one):
    r = reviewed(one)
    changed(provider="claude-code")(r)
    r.t3.provider = "claudeAgent"
    r.tick()
    assert "had another provider" in r.board.notes["1"][-1]


def test_the_reason_is_said_once_also_if_the_comment_fails(one, monkeypatch):
    r = reviewed(one)
    archived(r)
    comment = r.board.comment

    def offline(*_):
        raise TrackerError("offline")

    monkeypatch.setattr(r.board, "comment", offline)
    with pytest.raises(TrackerError):
        r.tick()
    monkeypatch.setattr(r.board, "comment", comment)
    r = replace_scheduler(r)
    r.t3.put("t", threadId=r.runs["1"]["thread"], status="running")
    r.tick()
    r.tick()
    assert sum("new thread" in n for n in r.board.notes["1"]) == 1
    assert sum("Task implement" in text for _, text in to_agents(r)) == 2


def test_t3_being_offline_is_no_reason_for_a_new_thread(one, monkeypatch):
    r = reviewed(one)
    count = len(r.t3.launched)

    def offline(*_, **__):
        raise T3Error("offline")

    with monkeypatch.context() as patch:
        patch.setattr(r.t3, "show_thread", offline)
        with pytest.raises(T3Error):
            r.tick()
    r.tick()
    assert len(r.t3.launched) == count and to_agents(r)[-1][0] == builder(r)


def test_a_new_attempt_gets_new_threads(one):
    r = reviewed(one)
    old = builder(r)
    reply(r, "I can't.\nT3RIG BLOCKED")
    to(r, "1", "ready")
    reply(r, "Nothing to ask.\nT3RIG DONE")
    r.tick()
    assert builder(r) != old and to_agents(r)[-1][1].startswith("Task implement")


def test_a_state_file_from_the_version_before_goes_on(rig):  # noqa: F811
    """Its runs have none of the new keys."""
    r = once(rig, "review")
    reviewing(r)
    r.tick()
    state = json.loads(r.path.read_text())
    for key in ("threads", "checked", "skipped", "free"):
        state["runs"]["1"].pop(key, None)
    r.path.write_text(json.dumps(state))
    r = replace_scheduler(r)
    reply(r, "It breaks.\nT3RIG CHANGES")
    r.tick()
    assert to_agents(r)[-1][1].startswith("Task implement")
    assert "isn't in t3rig's records" in r.board.notes["1"][-1]
    push_fix(r)
    reply(r, "Fixed.\nT3RIG DONE")
    assert states(r) == {"1": "approve"}


# Records.


def test_the_history_keeps_each_time_a_thread_worked(runner):  # noqa: F811
    runner.tick()
    say(runner, "patched\nT3RIG DONE")
    runner.tick()
    say(runner, "wrong\nT3RIG CHANGES")
    runner.tick()
    say(runner, "fixed\nT3RIG DONE")
    records = runner.history.read()
    assert [(r["task"], r["round"]) for r in records] == [
        ("implement", 1),
        ("review", 1),
        ("implement", 2),
    ]
    assert records[0]["thread"] == records[2]["thread"]
    runner.history.add(records[2])  # Saved twice after a crash.
    assert len(runner.history.read()) == 3


def test_a_conversation_gets_only_what_it_hasnt_read(led):  # noqa: F811
    """`spec` goes back to its own thread. An answer it was given isn't new, but a comment from
    before the questions, which it never got, is."""
    tasks = led.project.tasks
    tasks = tasks | {"implement": replace(tasks["implement"], talks=True)}
    r = led
    r.project = replace(led.project, tasks=tasks)
    r.tick()
    r.board.comment("1", "earlier remark")
    r.t3.say(r.runs["1"]["thread"], "1. Blue?")
    r.t3.put("t", threadId=r.runs["1"]["thread"], status="completed")
    r.tick()
    r.board.comment("1", "green please")
    to(r, "1", "ready")
    r.tick()
    tid = r.runs["1"]["thread"]
    r.t3.say(tid, "Green.\nT3RIG DONE")
    r.tick()
    r.tick()
    r.t3.say(r.runs["1"]["thread"], "Wrong green.\nT3RIG CHANGES")
    r.t3.put("t", threadId=r.runs["1"]["thread"], status="completed")
    r.tick()
    r = restarted(r)
    r.tick()
    thread, text = to_agents(r)[-1]
    assert thread == tid and "earlier remark" in text and "Wrong green." in text
    assert "green please" not in text and "1. Blue?" not in text
