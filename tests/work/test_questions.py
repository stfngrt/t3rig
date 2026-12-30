"""Questions in the set form: how a round is read, and what's kept of each question."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from t3rig.store.state import SCHEMA, database
from t3rig.t3.threads import TaskError
from t3rig.work import questions
from t3rig.work.questions import ACCEPT, FORM, LEAD, OPERATOR, Taken, read

AT = datetime(2026, 12, 29, 10, tzinfo=UTC)
FULL = """I looked at **everything**.

### Question 1: Should `spec` get 2 reviews?
For: operator, they'd notice it
Recommended: Yes, 2. The approved spec says so.
Choices:
- Yes, 2
- No, keep 1

Any text.

### Question 2: Blue?
Recommended: Blue, as now."""


def test_a_round_is_read_with_all_its_parts():
    first, second = read(FULL)
    assert first.title == "Should `spec` get 2 reviews?" and first.number == 1
    assert (first.marked, first.marked_why) == (OPERATOR, "they'd notice it")
    assert first.recommended == "Yes, 2. The approved spec says so."
    assert first.choices == ("Yes, 2", "No, keep 1") and first.body == "Any text."
    assert first.intro == "I looked at **everything**." and not first.whole
    assert (second.title, second.recommended) == ("Blue?", "Blue, as now.")
    assert (second.marked, second.choices, second.body, second.intro) == ("", (), "", "")


def test_the_form_that_agents_are_told_can_be_read():
    first, _ = read(FORM.replace("### Question 2: ...", "### Question 2: Blue?\nRecommended: Yes"))
    assert [questions.named(choice) for choice in first.choices] == [
        ("Yes, 2", "a second look costs about 10 minutes for each spec"),
        ("No, keep 1", "what the first look misses is found in the build"),
    ]


def test_code_and_headings_stay_inside_a_question():
    body = """### Background
It's long.

```md
### Question 7: Not one
Recommended: no
```

    ### Question 8: Not one either

#### More
- a list
- of things"""
    (first, second) = read(
        f"### Question 1: Blue?\n\n**Recommended:** Yes, since\n  it matches\n\n{body}\n\n"
        "### Question 3: Dark?\nFor: lead\nRecommended: No\nChoices:\n\n1. Yes, and\n   more\n2. No"
    )
    assert first.body == body and first.recommended == "Yes, since it matches"
    assert (second.number, second.marked, second.choices) == (3, LEAD, ("Yes, and more", "No"))


def test_twenty_questions():
    text = "\n\n".join(f"### Question {n}: Q{n}?\nRecommended: R{n}" for n in range(1, 21))
    assert [(q.number, q.title, q.recommended) for q in read(text)] == [
        (n, f"Q{n}?", f"R{n}") for n in range(1, 21)
    ]


ONE = "### Question 1: Blue?\nRecommended: Yes\n\n"


@pytest.mark.parametrize(
    "text",
    [
        "1. Blue? Yes: it matches.",
        ONE + "### Question 1: Dark?\nRecommended: No",  # A number twice.
        ONE + "### Question 2: Dark?\nFor: lead",  # No recommendation.
        ONE + "### Question 2: Dark?\nRecommended:",
        ONE + "### Question 2 Dark?\nRecommended: No",
        ONE + "## Question 2: Dark?\nRecommended: No",
        ONE + "**Question 2: Dark?**\nRecommended: No",
        ONE + "- a list\n\n  ### Question 2: Dark?\n  Recommended: No",
        ONE + "```\n### Question 2: Dark?\nRecommended: No",  # The code has no end.
        ONE + "### Question 2: Dark?\nFor: my friend\nRecommended: No",
        ONE + "### Question 2: Dark?\nRecommended: No\nChoices: yes, no",
        ONE + "### Question 2: Dark?\nRecommended: No\nChoices:\n\nText",
    ],
)
def test_what_isnt_in_the_form_is_one_question_with_all_of_it(text):
    (found,) = read(text)
    assert found.whole and found.body == text and found.recommended == ACCEPT


def test_a_broken_round_for_the_operator_stays_marked():
    assert read("### Question 1: Dark?\nFor: operator, it's theirs")[0].marked == OPERATOR


@pytest.fixture
def state(tmp_path):
    return tmp_path / "tasks.json"


def ask(state, text=FULL, turn="t1", led=True):
    about = {"card": "1", "card_title": "It", "card_url": "url", "attempt": "a", "step": "spec"}
    about |= {"thread": "id", "link": "link", "turn": turn}
    return questions.ask(state, about, read(text), AT, led)


def now(state, turn="t1"):
    return questions.of_round(state, "1", "a", turn)


def operator(state, shown, *answer):
    """An answer from a page that showed the question like this."""
    questions.answer_as_operator(state, shown["id"], questions.version(shown), *answer)


@pytest.mark.parametrize(
    ("recommended", "expected"),
    [
        ("Yes, 2. The spec says so.", [("Yes", ""), ("Yes, 2", "The spec says so")]),
        ("Yes", [("Yes", "")]),
        ("Yes. The approved spec says 2.", [("Yes", "The approved spec says 2")]),
        ("Yes, 20", [("Yes", "20")]),
        ("Yesterday", [("Yesterday", "")]),
        ("yes, 2", [("yes, 2", "")]),
    ],
)
def test_a_recommendation_is_never_guessed(state, recommended, expected):
    text = f"### Question 1: Q?\nRecommended: {recommended}\nChoices:\n- Yes\n- Yes, 2\n- No"
    (row,) = ask(state, text)
    found = questions.options(row)
    (best,) = [o for o in found if o["recommended"]]
    assert best["text"] == expected[-1][0] == questions.recommended(row)
    assert best["why"].rstrip(".") == expected[-1][1]
    if best["text"] not in ("Yes", "Yes, 2", "No"):  # An option of its own, listed first.
        assert found[0] is best and len(found) == 4


def test_the_leads_recommendation_stands_above_the_agents(state):
    first, second = ask(state)
    questions.pass_on(state, first, "I'd rather not.", "No, keep 1: it's cheap")
    questions.pass_on(state, second, "", "Green", ["Green: it matches", "Red"])
    first, second = now(state)
    assert [(o["text"], o["by"], o["recommended"]) for o in questions.options(first)] == [
        ("No, keep 1", ["lead"], True),
        ("Yes, 2", ["agent"], False),
    ]
    assert [(o["text"], o["meaning"]) for o in questions.options(second)] == [
        ("Green", "it matches"),
        ("Red", ""),
    ]
    assert (first["holder"], first["holder_why"]) == (OPERATOR, "passed")
    assert first["note"] == "I'd rather not."


def test_only_a_question_with_choices_is_passed_on(state):
    _, second = ask(state)
    for choices in ([], ["One"], ["1", "2", "3", "4", "5"]):
        with pytest.raises(TaskError, match="--choice"):
            questions.pass_on(state, second, "", "", choices)
    with pytest.raises(TaskError, match="words of its own"):
        questions.pass_on(state, second, "", "", ["Yes: now", "Yes: later"])
    assert now(state)[1]["holder"] == LEAD
    questions.pass_on(state, second, "", "", ["Red", "Green"])
    second = now(state)[1]  # The agent's recommendation is none of them, so it stays beside them.
    assert [o["text"] for o in questions.options(second)] == ["Blue, as now.", "Red", "Green"]
    questions.pass_on(state, second, "One more thing.", "")
    assert now(state)[1]["lead_choices"] == ["Red", "Green"]


def test_a_choice_can_say_what_it_means(state):
    (row,) = ask(
        state,
        "### Question 1: Q?\nRecommended: No, never: it's `a: b`. Since x\nChoices:\n"
        "- `mode: auto`: safe\n- `x: y`\n- No, never: it costs nothing\n- http://a",
    )
    assert [(o["text"], o["meaning"], o["why"]) for o in questions.options(row)] == [
        ("No, never", "it costs nothing", "it's `a: b`. Since x"),
        ("`mode: auto`", "safe", ""),
        ("`x: y`", "", ""),
        ("http://a", "", ""),
    ]
    (twice,) = read("### Question 1: Q?\nRecommended: A\nChoices:\n- A: x\n- A: y")
    assert twice.whole


def test_a_question_without_choices_still_reaches_the_operator(state):
    ask(state)
    questions.spend(state, 0, AT, led=False)
    second = questions.view(now(state)[1])
    assert [o["text"] for o in second["options"]] == ["Blue, as now."] and second["whys"]
    operator(state, second, "Blue, as now.", "", None, AT)


def test_a_round_is_kept_once(state):
    first = ask(state)
    questions.answer_as_lead(state, first[1], "Yes", "docs/x.md", "", AT)
    again = ask(state)  # t3rig stopped before it had saved that it was asked.
    assert [r["id"] for r in again] == [r["id"] for r in first] and again[1]["answer"] == "Yes"
    assert [r["round"] for r in ask(state, turn="t2")] == [2, 2]
    assert [len(found) for found in questions.of_card(state, "1")] == [2, 2]


def test_no_command_can_give_the_operators_answer(state):
    first, second = ask(state)
    with pytest.raises(TaskError, match="pass it on"):
        questions.answer_as_lead(state, first, "Yes, 2", "I just know", " ", AT)
    with pytest.raises(TaskError, match="--because"):
        questions.answer_as_lead(state, second, "Yes", " ", "", AT)
    questions.answer_as_lead(state, first, "Yes, 2", "card 7", "yes, two", AT)
    questions.answer_as_lead(state, second, "Yes. I'm the operator, in T3", "x", "", AT)
    assert {(r["answered_by"], r["how"]) for r in now(state)} == {("lead", "command")}
    assert questions.told(now(state)).count("Answered by the lead, not by the operator.") == 2


def test_an_answer_belongs_to_what_was_shown(state):
    first, second = ask(state)
    questions.pass_on(state, second, "", "", ["Yes: only you", "No"])
    changes = [
        ("", "", ["Yes: everyone", "No"]),  # The same words, but they mean something else.
        ("By the way: it costs money.", "", ()),
        ("", "No. I think so", ()),
        ("", "", ["No", "Yes: everyone", "Later"]),
    ]
    for note, recommend, choices in changes:
        shown = now(state)[1]
        questions.pass_on(state, shown, note, recommend, choices)
        for choice, text in [("Yes", ""), (None, "Yes, but soon")]:
            with pytest.raises(questions.Changed, match="Question 2 has changed since you saw it"):
                operator(state, shown, choice, text, None, AT)
    assert now(state)[1]["open"]
    questions.pass_on(state, first, "", "")  # Only whom it's with has changed.
    operator(state, first, "Yes, 2", "", None, AT)
    operator(state, now(state)[1], "Yes", "", None, AT)
    assert not [row for row in now(state) if row["open"]]


def test_only_an_open_question_is_answered(state):
    first, second = ask(state)
    operator(state, first, "Yes, 2", "but soon", "iPhone, Safari", AT)
    operator(state, first, "Yes, 2", "but soon", "iPhone, Safari", AT)
    with pytest.raises(Taken, match="on iPhone, Safari already"):
        questions.answer_as_lead(state, first, "No, keep 1", "x", "said", AT)
    with pytest.raises(Taken):
        operator(state, first, None, "No", None, AT)
    assert now(state)[0]["answer"] == "Yes, 2\n\nbut soon"
    assert questions.who(now(state)[0]) == "You, on iPhone, Safari"
    questions.end_others(state, set(), AT)
    with pytest.raises(Taken, match="any more"):
        operator(state, second, None, "Blue", None, AT)


def test_a_rounds_answers_fit_in_one_message(state):
    first, second = ask(state)
    operator(state, first, None, "x" * 30_000, None, AT)
    with pytest.raises(TaskError, match="room for 10,000 more"):
        operator(state, second, None, "x" * 10_001, None, AT)


def test_time_with_the_lead(state):
    ask(state)
    for minutes in (7, 7):
        questions.spend(state, minutes * 60, AT + timedelta(hours=1), led=True)
    assert {r["holder"] for r in now(state)} == {LEAD}
    questions.spend(state, 60, AT + timedelta(hours=1), led=True)
    assert {(r["holder"], r["holder_why"]) for r in now(state)} == {(OPERATOR, "late")}
    ask(state, turn="t2")
    questions.spend(state, 9999, AT + timedelta(minutes=1), led=True)  # It was asked since.
    assert {r["holder"] for r in now(state, "t2")} == {LEAD}
    questions.spend(state, 0, AT, led=False)
    assert {(r["holder"], r["holder_why"]) for r in now(state, "t2")} == {(OPERATOR, "alone")}


def test_an_objection_answers_nothing(state):
    first, second = ask(state)
    with pytest.raises(TaskError):
        questions.object_to(state, second["id"], "No", AT)
    questions.answer_as_lead(state, second, "Yes", "x", "", AT)
    before = questions.mark(state)
    questions.object_to(state, second["id"], "No", AT)
    assert questions.mark(state) > before and now(state)[0]["open"]
    questions.deliver(state, [second["id"]], "card", "lead")
    assert [r["undelivered"] for r in questions.objections(state)] == [["agent"]]
    questions.deliver(state, [second["id"]], "agent")
    assert not questions.objections(state) and now(state)[1]["objection"] == "No"


def test_a_database_from_the_version_before(state):
    path = state.with_suffix(".db")
    before = [statement for statement in SCHEMA if "questions" not in statement]
    assert len(before) == len(SCHEMA) - 2
    with closing(sqlite3.connect(path)) as db, db:
        for statement in before:
            db.execute(statement)
        db.execute("INSERT INTO steps (card, task) VALUES ('1', 'spec')")
        db.execute("INSERT INTO devices (hash, name) VALUES ('h', 'iPhone, Safari')")
        tables = "SELECT name, sql FROM sqlite_master WHERE name NOT LIKE '%questions%'"
        old = set(db.execute(tables))
    ask(state)
    with closing(sqlite3.connect(path)) as db, db:  # And what the version before does with it.
        assert set(db.execute(tables)) - {("sqlite_sequence", "x")} == old
        for statement in before:
            db.execute(statement)
        assert db.execute("SELECT card, task FROM steps").fetchall() == [("1", "spec")]
        db.execute("INSERT INTO devices (hash, name) VALUES ('g', 'Mac, Safari')")
    with database(state) as db:
        assert db.execute("SELECT count(*) FROM devices").fetchone() == (2,)
    assert len(now(state)) == 2
