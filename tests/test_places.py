"""With merge requests, a card keeps its place from its builder's start until it's merged and live,
so Ready is the queue. One place, unless a test says otherwise."""

from dataclasses import replace

import pytest
from test_merge_requests import (  # noqa: F401
    build,
    git,
    merge,
    replace_scheduler,
    reply,
    rig,
    to_lead,
    worktree,
)

from t3rig.page import BoardServer
from t3rig.pause import pause, resume
from t3rig.state import load_state, save_state


def ready(rig, *cards, labels=()):  # noqa: F811
    for card in cards:
        row = next(iter(rig.board.rows.values()))
        rig.board.rows[card] = replace(row, id=card, state="ready", labels=frozenset(labels))
        rig.board.notes[card] = []
        worktree(rig, card)


def states(rig):  # noqa: F811
    return {card: row.state for card, row in rig.board.rows.items()}


def to(rig, card, state):  # noqa: F811
    rig.board.rows[card] = replace(rig.board.rows[card], state=state)


def note(rig, card):  # noqa: F811
    """What the board page says the card waits for."""
    server = BoardServer(rig, 30)
    article = server.fragment("board").partition(f'data-id="{card}"')[2].partition("</article>")[0]
    return article.partition('class="note">')[2].partition("<")[0].replace("&#39;", "'")


@pytest.mark.parametrize("restart", [False, True])
def test_the_next_card_starts_once_the_last_is_live(rig, restart):  # noqa: F811
    ready(rig, "2", "3")
    build(rig, "1")
    if restart:
        rig = replace_scheduler(rig)
    rig.tick()
    assert states(rig) == {"1": "approve", "2": "ready", "3": "ready"}
    assert note(rig, "2") == "Starts when #1 is merged" and note(rig, "3") == ""
    merge(rig)
    rig.tick()
    assert states(rig) == {"2": "running", "3": "ready"}
    assert note(rig, "3") == "Starts when #2's agents are done or ask something"


@pytest.mark.parametrize("restart", [False, True])
def test_needs_answer_after_a_build_keeps_the_place(rig, restart):  # noqa: F811
    ready(rig, "2")
    build(rig, "1", request=False)
    if restart:
        rig = replace_scheduler(rig)
    rig.tick()
    assert states(rig) == {"1": "blocked", "2": "ready"} and "1" not in rig.runs
    assert note(rig, "2") == "Starts when #1 is merged"
    to(rig, "1", "ready")
    rig.tick()
    assert states(rig) == {"1": "running", "2": "ready"}


@pytest.mark.parametrize(
    ("after", "end"), [("approve", "closed"), ("blocked", "done"), ("blocked", None)]
)
def test_taking_a_card_away_frees_its_place(rig, after, end):  # noqa: F811
    ready(rig, "2")
    build(rig, "1", request=after == "approve")
    assert states(rig)["1"] == after
    if end == "closed":
        row = rig.board.rows.pop("1")
        rig.tick()
        assert states(rig) == {"2": "ready"}  # Paging can skip a card.
        rig.board.rows = {"1": row, **rig.board.rows}
        rig.tick()
        assert states(rig)["2"] == "ready"
        del rig.board.rows["1"]
        rig.tick()
    else:
        to(rig, "1", end)
    rig.tick()
    assert states(rig)["2"] == "running" and not rig.places


def test_a_card_that_changed_nothing_frees_its_place(rig):  # noqa: F811
    ready(rig, "2")
    build(rig, "1", commit=False, push=False, request=False)
    assert states(rig) == {"1": "done", "2": "running"}


def test_a_closed_merge_request_keeps_the_place(rig):  # noqa: F811
    ready(rig, "2")
    build(rig, "1")
    rig.board.requests["issue-1"] = replace(rig.board.requests["issue-1"], state="closed")
    rig.tick()
    rig.tick()
    assert states(rig) == {"1": "approve", "2": "ready"}


def test_a_card_waiting_for_answers_holds_nobody_up_and_its_builder_waits(rig):  # noqa: F811
    ready(rig, "2", "3")
    worktree(rig, "1")
    reply(rig, "1. Blue?", "1")
    assert states(rig) == {"1": "blocked", "2": "running", "3": "ready"}
    build(rig, "2")
    to(rig, "1", "ready")
    rig.tick()  # The answer reaches the step although the place is taken.
    reply(rig, "Blue it is.\nT3RIG DONE", "1")
    launched = len(rig.t3.launched)
    for _ in range(3):
        rig.tick()
    rig = replace_scheduler(rig)
    rig.tick()
    assert states(rig) == {"1": "running", "2": "approve", "3": "ready"}
    assert len(rig.t3.launched) == launched and "thread" not in rig.runs["1"]
    assert note(rig, "1") == "Starts when #2 is merged"
    assert note(rig, "3") == "Starts when #2 is merged and #1 is merged"
    merge(rig, "2")
    rig.tick()
    rig.tick()
    assert "implement" in rig.t3.launched[-1]["title"] and rig.places == {"1": False}
    assert states(rig) == {"1": "running", "3": "ready"}


def test_a_builder_that_asks_keeps_its_place(rig):  # noqa: F811
    tasks, flows = rig.project.tasks, rig.project.workflows
    asks = tasks | {"implement": replace(tasks["implement"], talks=True)}
    change = replace(flows["change"], steps=("implement", "review"))
    rig.project = replace(rig.project, tasks=asks, workflows=flows | {"change": change})
    ready(rig, "2")
    worktree(rig, "1")
    reply(rig, "1. Blue?", "1")
    rig = replace_scheduler(rig)
    for _ in range(2):
        rig.tick()
    assert states(rig) == {"1": "blocked", "2": "ready"} and rig.places == {"1": False}
    asked = rig.runs["1"]["thread"]
    rig.board.comment("1", "Blue")
    to(rig, "1", "ready")
    rig.tick()
    assert states(rig) == {"1": "running", "2": "ready"} and rig.runs["1"]["thread"] == asked


def test_two_waiting_builders_dont_block_each_other(rig):  # noqa: F811
    ready(rig, "2", "3")
    worktree(rig, "1")
    reply(rig, "1. Blue?", "1")
    reply(rig, "1. Green?", "2")
    build(rig, "3")
    for card in ("1", "2"):
        to(rig, card, "ready")
        rig.tick()
        reply(rig, "Thanks.\nT3RIG DONE", card)
    merge(rig, "3")
    rig.tick()
    rig.tick()
    assert rig.places == {"1": False} and "thread" in rig.runs["1"]
    assert "thread" not in rig.runs["2"]


@pytest.mark.parametrize("no", [False, True])
def test_a_card_with_a_place_never_waits_for_one(rig, no):  # noqa: F811
    ready(rig, "2")
    build(rig, "1")
    if no:
        to(rig, "1", "ready")
    else:
        rig.board.requests["issue-1"] = replace(rig.board.requests["issue-1"], behind=True)
    rig.tick()
    assert states(rig) == {"1": "running", "2": "ready"}
    assert any(text.startswith("Back to implement for #1 ") for _, text in rig.t3.sent)


def test_cards_start_in_board_order(rig):  # noqa: F811
    ready(rig, "2", "3")
    rows = rig.board.rows
    rig.board.rows = {card: rows[card] for card in ("3", "1", "2")}
    rig.tick()
    assert list(rig.runs) == ["3"]
    assert note(rig, "1").startswith("Starts when #3") and note(rig, "2") == ""


def test_a_plan_and_its_children_dont_block_each_other(rig):  # noqa: F811
    ready(rig, "1", labels={"workflow::plan"})
    reply(rig, "Agree?\nT3RIG BLOCKED")
    ready(rig, "2")
    rig.tick()
    assert states(rig) == {"1": "blocked", "2": "running"}  # No place while it needs an answer.
    build(rig, "2")
    to(rig, "1", "ready")
    rig.tick()
    assert states(rig) == {"1": "running", "2": "approve"}  # A plan needs no place.
    at_work(rig, "1")
    rig.board.rows["3"] = replace(rig.board.rows["2"], id="3", state=None)
    merge(rig, "2")
    rig.tick()
    reply(rig, "T3RIG WAIT #3")
    ready(rig, "3")
    build(rig, "3")
    merge(rig, "3")
    rig.tick()
    rig.tick()
    assert "Child #3 reached Done" in rig.t3.sent[-1][1]


def test_a_spec_waiting_for_approval_takes_no_place(rig):  # noqa: F811
    flows = rig.project.workflows
    spec = replace(flows["change"], steps=("ready-check",), then="change")
    rig.project = replace(rig.project, workflows=flows | {"spec": spec})
    ready(rig, "1", labels={"workflow::spec"})
    ready(rig, "2")
    reply(rig, "Written.\nT3RIG DONE", "1")
    assert states(rig) == {"1": "blocked", "2": "running"}


def test_a_built_card_that_becomes_a_plan_gives_its_place_to_its_children(rig):  # noqa: F811
    ready(rig, "3")
    build(rig, "1", request=False)
    assert states(rig) == {"1": "blocked", "3": "ready"} and rig.places
    ready(rig, "1", labels={"workflow::plan"})
    rig.tick()
    assert states(rig) == {"1": "running", "3": "ready"}  # Its agent works, so it takes a place.
    reply(rig, "T3RIG WAIT #3", "1")
    assert states(rig)["3"] == "running"
    build(rig, "3")
    merge(rig, "3")
    rig.tick()
    rig.tick()
    assert "Child #3 reached Done" in rig.t3.sent[-1][1]


def test_a_built_card_that_becomes_a_spec_frees_its_place_until_it_builds(rig):  # noqa: F811
    flows = rig.project.workflows
    spec = replace(flows["change"], steps=("ready-check",), then="change")
    rig.project = replace(rig.project, workflows=flows | {"spec": spec})
    ready(rig, "2")
    build(rig, "1", request=False)
    to(rig, "1", "ready")
    rig.board.rows["1"] = replace(rig.board.rows["1"], labels=frozenset({"workflow::spec"}))
    reply(rig, "Written.\nT3RIG DONE", "1")
    assert states(rig) == {"1": "blocked", "2": "running"}


def test_more_places_need_only_one_to_end(rig):  # noqa: F811
    rig.project = replace(rig.project, parallel=2)
    ready(rig, "2", "3")
    worktree(rig, "1")
    rig.tick()
    rig.t3.put("t", threadId=rig.runs["2"]["thread"], status="running")
    build(rig, "1")
    build(rig, "2")
    rig.tick()
    assert states(rig)["3"] == "ready"
    assert note(rig, "3") == "Starts when #1 is merged or #2 is merged"


def test_an_older_t3rigs_state_keeps_the_places_of_built_cards(rig):  # noqa: F811
    ready(rig, "2")
    build(rig, "1")
    state = load_state(rig.path)
    del state["places"]
    save_state(rig.path, state)
    rig = replace_scheduler(rig)
    rig.tick()
    assert states(rig) == {"1": "approve", "2": "ready"}


def test_without_merge_requests_places_work_as_before(rig):  # noqa: F811
    rig.project = replace(rig.project, merge_requests=False)
    ready(rig, "2")
    build(rig, "1")
    assert states(rig) == {"1": "done", "2": "running"} and not rig.places
    reply(rig, "Stuck.\nT3RIG BLOCKED", "2")
    ready(rig, "3")
    rig.tick()
    assert states(rig)["3"] == "running"


def test_a_comment_given_to_the_builder_isnt_told(rig):  # noqa: F811
    rig.tick()
    build(rig, "1")
    rig.board.mr_notes["1"] = [(71, "Rename it")]
    rig.board.say(71, "1", "Rename it", merge_request=True)
    to(rig, "1", "ready")
    rig.tick()
    assert "Rename it" in [text for thread, text in rig.t3.sent if thread != "lead"][-1]
    assert not any("commented" in text for text in to_lead(rig))
    rig.board.say(72, "1", "And this", merge_request=True)
    rig.tick()
    rig.tick()
    assert [text for text in to_lead(rig) if "commented" in text] == [
        "t3rig: the operator commented on the merge request of card #1. link72"
    ]


# A card that builds nothing to merge needs no place, only fewer agents at work than places.


@pytest.fixture
def specs(rig):  # noqa: F811
    flows = rig.project.workflows
    spec = replace(flows["change"], steps=("ready-check",), then="change")
    rig.project = replace(rig.project, workflows=flows | {"spec": spec})
    return rig


SPEC = {"workflow::spec"}


def at_work(rig, card):  # noqa: F811
    """The card's agent hasn't finished yet."""
    rig.t3.put("t", threadId=rig.runs[card]["thread"], status="running")


@pytest.mark.parametrize("request_open", [True, False])  # In Approve, or in Needs answer.
def test_a_spec_starts_past_a_build_while_a_merge_waits(specs, request_open):
    build(specs, "1", request=request_open)
    kept = states(specs)["1"]
    ready(specs, "2")
    ready(specs, "3", "4", labels=SPEC)
    hold = pause(specs.path, "a test")
    specs.tick()
    assert hold and states(specs) == {"1": kept, "2": "ready", "3": "ready", "4": "ready"}
    assert note(specs, "3") == "Starts after resume"
    resume(specs.path)
    assert note(specs, "2") == "Starts when #1 is merged"
    assert note(specs, "3") == "Starts next" and note(specs, "4") == ""
    specs.tick()
    at_work(specs, "3")
    specs.tick()
    assert states(specs) == {"1": kept, "2": "ready", "3": "running", "4": "ready"}
    done = "#3's agents are done or ask something"
    assert note(specs, "2") == f"Starts when #1 is merged and {done}"
    assert note(specs, "4") == f"Starts when {done}"
    reply(specs, "Written.\nT3RIG DONE", "3")
    assert states(specs) == {"1": kept, "2": "ready", "3": "blocked", "4": "running"}
    reply(specs, "1. Blue?", "4")
    assert states(specs)["4"] == "blocked" and states(specs)["2"] == "ready"


def test_the_build_starts_after_the_merge(specs):
    build(specs, "1")
    ready(specs, "2")
    ready(specs, "3", labels=SPEC)
    specs.tick()
    at_work(specs, "3")
    merge(specs)
    specs.tick()
    specs.tick()
    assert states(specs) == {"2": "ready", "3": "running"}  # The spec's agent takes the place.
    reply(specs, "Written.\nT3RIG DONE", "3")
    assert states(specs) == {"2": "running", "3": "blocked"}


def test_no_spec_starts_while_a_build_is_at_work(specs):
    ready(specs, "2")
    ready(specs, "3", labels=SPEC)
    worktree(specs, "1")
    for text in ("Nothing to ask.", "Built."):  # Also not between two steps.
        reply(specs, f"{text}\nT3RIG DONE")
        assert states(specs)["3"] == "ready"
        assert note(specs, "2") == "Starts when #1 is merged"
        assert note(specs, "3") == "Starts when #1's agents are done or ask something"


def test_a_spec_that_wont_overtake_the_build_ahead_promises_nothing(specs):
    ready(specs, "1", labels=SPEC)
    ready(specs, "2")
    ready(specs, "3", labels=SPEC)
    specs.tick()
    assert note(specs, "2") == "Starts when #1's agents are done or ask something"
    assert note(specs, "3") == ""
    reply(specs, "Written.\nT3RIG DONE", "1")
    assert states(specs) == {"1": "blocked", "2": "running", "3": "ready"}


def test_a_waiting_builder_gets_the_free_place_before_a_spec(specs):
    worktree(specs, "1")
    ready(specs, "2")
    reply(specs, "1. Blue?", "1")
    build(specs, "2")
    to(specs, "1", "ready")
    specs.tick()
    ready(specs, "3", labels=SPEC)
    merge(specs, "2")
    reply(specs, "Blue it is.\nT3RIG DONE", "1")
    assert states(specs) == {"1": "running", "3": "ready"} and "thread" not in specs.runs["1"]
    assert note(specs, "3") == "Starts when #1's agents are done or ask something"
    specs.tick()
    assert "implement" in specs.t3.launched[-1]["title"] and states(specs)["3"] == "ready"


def test_a_plan_goes_on_while_a_merge_waits(specs):
    ready(specs, "1", labels={"workflow::plan"})
    ready(specs, "2", "3")
    specs.board.rows["3"] = replace(specs.board.rows["3"], state=None)
    reply(specs, "T3RIG WAIT #3", "1")
    build(specs, "2")
    specs.board.rows["3"] = replace(specs.board.rows["3"], state="done")
    specs.tick()
    assert states(specs)["2"] == "approve"
    assert "Child #3 reached Done" in specs.t3.sent[-1][1]
