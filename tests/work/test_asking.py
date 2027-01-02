"""A question round on its way: to the lead, to the operator, and with all answers to the agent."""

import io
import re
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from t3rig.cli import main
from t3rig.config.project import load_project
from t3rig.pages.app import create_app
from t3rig.pages.page import BoardServer
from t3rig.services.boards import by_person
from t3rig.work import questions
from t3rig.work.pause import pause, resume
from t3rig.work.prompts import ANSWERED, OBJECTED, OBJECTION
from t3rig.work.scheduler import Scheduler, lead_file, state_file
from tests.pages.test_cards import Pages, refused
from tests.pages.test_markdown import HOSTILE, Seen
from tests.work.test_scheduler import EXAMPLE, runner, speccing, to_lead  # noqa: F401
from tests.work.test_talks import rounds, talking, thread, to, turn  # noqa: F401

FIVE = """I looked at the spec.

### Question 1: Blue?
Recommended: Yes
Choices:
- Yes: it matches
- No: it stands out

### Question 2: Dark?
Recommended: Yes
Choices:
- Yes
- No

### Question 3: Large?
For: lead
Recommended: Yes
Choices:
- Yes
- No

### Question 4: Public?
For: operator, only they may say so
Recommended: No
Choices:
- Yes
- No

### Question 5: Loud?
Recommended: No"""


class Moment:
    def __init__(self, scheduler):
        self.at = datetime(2026, 12, 29, 10, tzinfo=UTC)
        scheduler.clock = lambda: self.at

    def __call__(self, scheduler, minutes):
        self.at += timedelta(minutes=minutes)
        scheduler.tick()


@pytest.fixture
def five(talking):  # noqa: F811
    talking.moment = Moment(talking)
    turn(talking, FIVE)
    return talking


def now(rig):
    run = rig.runs["1"]
    return questions.of_round(rig.path, "1", run["attempt"], run["asked"])


def lead_says(rig, number, answer="Yes", said=""):
    row = now(rig)[number - 1]
    questions.answer_as_lead(rig.path, row, answer, "docs/x.md", said, rig.clock())


def operator_says(rig, number, answer="Yes", device=None):
    row = now(rig)[number - 1]
    shown = (row["id"], questions.version(row))
    questions.answer_as_operator(rig.path, *shown, None, answer, device, rig.clock())


def messages(rig):
    return [text for tid, text in rig.t3.sent if tid != "lead"][1:]  # Without its prompt.


def state(rig):
    return rig.board.rows["1"].state


def test_only_a_card_with_questions_for_the_operator_offers_answer(talking):  # noqa: F811
    turn(talking, "### Question 1: Blue?\nFor: lead\nRecommended: Yes\nChoices:\n- Yes\n- No")
    pages = Pages(talking)

    def offered():
        pages.look()
        return ">Answer</a>" in pages.server.fragment("board")

    assert not offered()
    questions.pass_on(talking.path, now(talking)[0], "", "")
    assert offered()
    operator_says(talking, 1)
    assert not offered()


def test_a_round_of_five(five):
    (told,) = to_lead(five)
    assert "asks 5 questions, and marks 4 for the operator" in told
    assert "`t3rig questions 1`" in told
    lead_says(five, 1)
    lead_says(five, 2, "No")
    with pytest.raises(questions.TaskError, match="pass it on"):
        lead_says(five, 4)
    questions.pass_on(five.path, now(five)[3], "I'd say no too.", "")
    five.moment(five, 10)
    five.moment(five, 4)
    assert [row["holder"] for row in now(five)] == ["lead", "lead", "lead", "operator", "lead"]
    five.moment(five, 1)
    assert [now(five)[n]["holder_why"] for n in (2, 3, 4)] == ["late", "passed", "late"]
    lead_says(five, 3)  # It still can, until the operator has.
    operator_says(five, 4, "Never")
    five.tick()
    assert state(five) == "blocked" and not messages(five)
    operator_says(five, 5, "A bit", "iPhone, Safari")
    five.tick()
    (sent,) = messages(five)
    (posted,) = rounds(five, "· answers")
    assert posted.partition("\n\n")[2] in sent and "iPhone" not in posted
    answers = re.findall(r"### Question (\d): .*\n> (.*)\n\nAnswered by the (lead|operator)", sent)
    assert answers == [
        ("1", "Yes", "lead"),
        ("2", "No", "lead"),
        ("3", "Yes", "lead"),
        ("4", "Never", "operator"),
        ("5", "A bit", "operator"),
    ]
    assert state(five) == "running"
    five.tick()  # The thread still shows the old turn.
    assert len(messages(five)) == 1 and state(five) == "running"


def test_a_round_is_with_the_operator_without_a_lead(speccing):  # noqa: F811
    speccing.tick()
    turn(speccing, FIVE)
    assert {(r["holder"], r["holder_why"]) for r in now(speccing)} == {("operator", "alone")}


def test_the_leads_time_stands_still_while_paused_or_stopped(five):
    five.moment(five, 10)
    pause(five.path, "by a test")
    five.moment(five, 60)
    five.moment(five, 60)
    resume(five.path)
    five.moment(five, 60)  # Up to here it was paused.
    again = Scheduler(five.project, five.board, five.t3, five.path)
    again.clock = lambda: five.moment.at
    five.moment(again, 60)
    assert {row["holder"] for row in now(again)} == {"lead"}
    five.moment(again, 5)
    assert {row["holder"] for row in now(again)} == {"operator"}


def test_ready_in_the_tracker_answers_nothing(five):
    five.board.comment("1", "Yes to all.\n\n🤖 Claude, the project's lead")
    before = len(to_lead(five))
    for _ in range(2):
        to(five, "ready")
        five.tick()
        assert state(five) == "blocked" and all(row["open"] for row in now(five))
        assert len(rounds(five, "moving this card doesn't answer")) == 1
    assert "- Question 4: Public?" in rounds(five, "moving this card")[0]
    assert not messages(five) and len(to_lead(five)) == before
    pause(five.path, "by a test")
    to(five, "ready")
    five.tick()
    assert state(five) == "blocked"


def test_what_went_wrong(talking):  # noqa: F811
    """Five questions for the lead and two for the operator, and then a move without a comment."""
    text = "\n\n".join(
        f"### Question {n}: Q{n}?\nFor: {'lead' if n < 6 else 'operator, security'}\n"
        "Recommended: Yes\nChoices:\n- Yes\n- No"
        for n in range(1, 8)
    )
    turn(talking, text)
    for n in range(1, 6):
        lead_says(talking, n)
    for n in (6, 7):
        questions.pass_on(talking.path, now(talking)[n - 1], "", "")
    to(talking, "ready")
    talking.tick()
    pages = Pages(talking)
    assert state(talking) == "blocked" and not messages(talking)
    assert [q["number"] for q in pages.card()["round"]["mine"]] == [6, 7]
    assert "2 questions" in pages.server.fragment("asks")


def test_a_comment_with_ready_answers_what_is_open(five):
    lead_says(five, 1)
    five.board.comment("1", "Do as you like")
    to(five, "ready")
    five.tick()
    (sent,) = messages(five)
    assert "docs/x.md" in sent and "Do as you like" in sent and state(five) == "running"
    assert [row["how"] for row in now(five)] == ["command"] + ["comment"] * 4
    assert questions.who(now(five)[1]) == "In a comment"


@pytest.mark.parametrize("replied", [False, True])
def test_an_answer_in_t3_answers_what_is_open(five, replied):
    lead_says(five, 1)
    if replied:
        five.t3.say(thread(five), "## Intent\nDark\nT3RIG DONE")
    else:
        five.t3.put("", threadId=thread(five), status="running")
    five.tick()
    (sent,) = messages(five)  # What the lead had answered isn't missing there.
    assert "docs/x.md" in sent and "in the thread in T3" in sent and state(five) == "running"
    assert [row["how"] for row in now(five)] == ["command"] + ["t3"] * 4
    five.tick()
    assert "Dark" not in five.board.rows["1"].body and len(messages(five)) == 1
    five.t3.put("", threadId=thread(five), status="completed")
    turn(five, "## Intent\nDark blue\nT3RIG DONE")
    assert "Dark blue" in five.board.rows["1"].body


def test_an_answer_in_t3_alone_needs_no_message(five):
    turn(five, "## Intent\nDark\nT3RIG DONE")
    assert "Dark" in five.board.rows["1"].body and not messages(five)
    assert len(rounds(five, "· answers")) == 1


def test_a_long_rounds_last_question_is_kept(talking):  # noqa: F811
    turn(talking, f"{'x' * 13_000}\n\n{FIVE}")
    assert len(now(talking)) == 5 and "Cut by t3rig" in rounds(talking, "question round")[0]


def test_a_card_taken_away_asks_nothing_any_more(five):
    (row, *_) = now(five)
    to(five, "done")
    five.tick()
    assert not questions.still_open(five.path)
    with pytest.raises(questions.Taken, match="any more"):
        shown = (row["id"], questions.version(row))
        questions.answer_as_operator(five.path, *shown, None, "Yes", None, five.clock())


# Objections.


def object_to(rig, number, text="Not so"):
    asked = questions.of_card(rig.path, "1")[0]
    questions.object_to(rig.path, asked[number - 1]["id"], text, rig.clock())


def heard(rig):
    return [text for text in to_lead(rig) if "differently" in text]


def test_an_objection_in_an_open_round_waits_for_the_answers(five):
    lead_says(five, 1)
    object_to(five, 1)
    five.tick()
    (posted,) = rounds(five, OBJECTION)
    assert by_person(posted) and 'question 1, "Blue?"' in posted and "Not so" in posted
    five.board.say(7, "1", posted)
    to(five, "ready")
    five.tick()  # It's the operator's comment, but it answers nothing else.
    assert state(five) == "blocked" and not messages(five) and len(heard(five)) == 1
    assert not [text for text in to_lead(five) if "commented" in text]
    for n in range(2, 6):
        operator_says(five, n)
    five.tick()
    (sent,) = messages(five)
    assert "Not so" in sent and sent.startswith(ANSWERED) and len(rounds(five, OBJECTION)) == 1


def test_an_objection_reaches_an_agent_at_work_at_once(five):
    lead_says(five, 1)
    for n in range(2, 6):
        operator_says(five, n)
    five.tick()
    five.t3.say(thread(five), "## Intent\nBlue\nT3RIG DONE")
    object_to(five, 1)
    five.tick()
    assert messages(five)[-1].startswith(OBJECTED) and len(messages(five)) == 2
    five.tick()  # Only a later turn counts.
    assert "Blue" not in five.board.rows["1"].body and len(messages(five)) == 2
    turn(five, "## Intent\nGreen\nT3RIG DONE")
    assert "Green" in five.board.rows["1"].body and len(heard(five)) == 1


def test_a_pause_holds_an_objection_unless_the_agent_works(five):
    lead_says(five, 1)
    lead_says(five, 2)
    for n in range(3, 6):
        operator_says(five, n)
    five.tick()
    sent = len(messages(five))
    pause(five.path, "by a test")
    five.t3.put("", threadId=thread(five), status="running")
    object_to(five, 1)
    five.tick()  # It works anyway.
    assert len(messages(five)) == sent + 1
    five.t3.say(thread(five), "## Intent\nBlue\nT3RIG DONE")
    five.t3.put("", threadId=thread(five), status="completed")
    object_to(five, 2)
    five.tick()
    assert len(messages(five)) == sent + 1 and len(heard(five)) == 2
    assert "Blue" not in five.board.rows["1"].body
    resume(five.path)
    five.tick()
    assert len(messages(five)) == sent + 2 and messages(five)[-1].startswith(OBJECTED)
    assert "Blue" not in five.board.rows["1"].body


def test_an_objection_after_the_conversation_reaches_the_lead(five):
    lead_says(five, 1)
    for n in range(2, 6):
        operator_says(five, n)
    five.tick()
    turn(five, "## Intent\nBlue\nT3RIG DONE")
    sent = len(messages(five))
    object_to(five, 1)
    five.tick()
    assert len(heard(five)) == 1 and not questions.objections(five.path)
    assert not [text for text in messages(five)[sent:] if text.startswith(OBJECTED)]
    five.tick()
    assert len(heard(five)) == len(rounds(five, OBJECTION)) == 1


# Stops.


class Stopped(BaseException):
    """t3rig was stopped here."""


@pytest.fixture
def real(talking, monkeypatch):  # noqa: F811
    """T3 that shows a sent message as a turn, as the real one does."""
    send = talking.t3.send

    def sends(tid, text):
        send(tid, text)
        if tid != "lead":
            talking.t3.say(tid, text, role="user")
            talking.t3.put("", threadId=tid, status="running")

    monkeypatch.setattr(talking.t3, "send", sends)
    return talking


def test_a_stop_between_any_two_steps_loses_and_doubles_nothing(real, monkeypatch, tmp_path):
    """Stops t3rig after the first thing it does, then after the second, and so on."""
    stops = 0
    left = None

    def stopping(owner, name):
        does = getattr(owner, name)

        def then_stops(*args, **more):
            nonlocal left, stops
            result = does(*args, **more)
            if left is not None:
                left -= 1
                if left < 0:
                    left, stops = None, stops + 1
                    raise Stopped
            return result

        monkeypatch.setattr(owner, name, then_stops)

    stopping(real.board, "comment")
    stopping(real.board, "move")
    stopping(real.t3, "send")
    for name in ("ask", "settle", "deliver"):
        stopping(questions, name)
    stopping(__import__("t3rig.work.scheduler").work.scheduler, "save_state")

    def goes_on(rig, after):
        nonlocal left
        left = after
        try:
            rig.tick()
        except Stopped:
            rig = Scheduler(rig.project, rig.board, rig.t3, rig.path)
        stopped, left = left is None, None
        for _ in range(3):
            rig.tick()
        return rig, stopped

    rig, after, stopped = real, 0, True
    while stopped:
        notes, sent = len(rig.board.notes["1"]), len(messages(rig))
        rig.t3.put("", threadId=thread(rig), status="completed")
        rig.t3.say(thread(rig), FIVE.replace("Blue", f"Blue {after}"))
        rig, asking = goes_on(rig, after)
        assert state(rig) == "blocked" and len(now(rig)) == 5
        lead_says(rig, 1)
        object_to_newest(rig)
        for n in range(2, 6):
            operator_says(rig, n)
        rig, answering = goes_on(rig, after)
        stopped = asking or answering
        said = rig.board.notes["1"][notes:]
        kinds = ["· questions", OBJECTION, "· answers"]
        assert [sum(kind in text for text in said) for kind in kinds] == [1, 1, 1], after
        assert len(said) == 3 and state(rig) == "running", after
        (told,) = messages(rig)[sent:]
        assert told.count("### Question") == 5 and told.count("Not so") == 1, after
        after += 1
    assert stops > 15


def object_to_newest(rig):
    questions.object_to(rig.path, now(rig)[0]["id"], "Not so", rig.clock())


# The pages.


@pytest.fixture
def pages(five):
    lead_says(five, 1)
    for n in (2, 4):
        questions.pass_on(five.path, now(five)[n - 1], "", "")
    return Pages(five)


def answer(pages, *answers):
    """As a page that shows the questions as they are now, unless `seen` says otherwise."""
    page = pages.get("/needs")
    for given in answers:
        seen = re.search(rf'data-question="{given["id"]}" data-seen="(\w+)"', page)
        given.setdefault("seen", seen[1] if seen else "gone")
    return pages.http.post("/api/questions/answers", json={"answers": list(answers)})


def test_needs_you_shows_only_the_operators_questions(pages):
    page = pages.get("/needs")
    mine, _, rest = page.partition("With the lead:")
    assert "2 questions" in mine and "1 of 2" in mine and "Dark?" in mine and "Public?" in mine
    assert "Only you can answer this: only they may say so." in mine
    assert "Large?" not in mine.partition("The lead answered")[0] and "Large?" in rest
    assert "The lead answered 1 other<" in mine and "docs/x.md" in mine
    assert "Answered for you" not in page and "checked" not in page
    assert pages.card()["need"] == "Its agent asks you 2 questions"


def test_a_card_whose_questions_are_with_the_lead_needs_nobody(five):
    pages = Pages(five)
    assert pages.card()["need"] == "" and "badge" not in pages.server.fragment("badge")
    assert "question" not in pages.server.fragment("asks")
    assert "Nothing needs you right now" in pages.get("/needs")
    assert "Its agent asks 5 questions, with the lead for now" in pages.get("/board")
    assert "With the lead: 5 questions, for less than a minute" in pages.get("/needs")


def test_answers_are_sent_in_parts(pages, five):
    two, four = now(five)[1]["id"], now(five)[3]["id"]
    found = answer(pages, {"id": two, "choice": "Yes", "text": "but soon"}).json()
    assert found == {"sent": [two], "refused": []}
    five.tick()
    assert now(five)[1]["answer"] == "Yes\n\nbut soon" and state(five) == "blocked"
    assert "1 question" in pages.server.fragment("asks")
    old = answer(pages, {"id": four, "seen": "x", "text": "Never"}).json()["refused"][0]
    assert "has changed since you saw it" in old["text"] and not old["taken"]
    found = answer(pages, {"id": two, "text": "No"}, {"id": four, "text": "Never"}).json()
    assert found["sent"] == [four] and found["refused"][0]["taken"]
    assert "answered by the operator already" in found["refused"][0]["text"]
    assert not messages(five)
    empty = answer(pages, {"id": now(five)[2]["id"]}).json()["refused"][0]
    assert "Write your answer to question 3" in empty["text"] and not empty["taken"]


def test_an_answer_waits_for_no_poll_and_no_service(pages, five, monkeypatch):
    monkeypatch.setattr(five.board, "cards", lambda: 1 / 0)
    assert answer(pages, {"id": now(five)[1]["id"], "text": "Green"}).json()["sent"]
    assert "Dark?" not in pages.get("/needs").partition("With the lead:")[0].partition("You ans")[0]


def test_the_page_refuses_to_move_a_card_with_open_questions(pages, five):
    move = {"from": "blocked", "to": "ready"}
    response = pages.http.post("/api/cards/1/move", json=move)
    assert response.status_code == 409 and response.json()["detail"]["to"] == "/cards/1#round"
    assert "still has 4 questions open" in response.json()["detail"]["text"]
    assert state(five) == "blocked"
    refused(pages.send("Green"), 409, "Load this page again")
    five.board.comment("1", "Do as you like")
    assert pages.http.post("/api/cards/1/move", json=move).is_success
    five.tick()
    assert "Do as you like" in messages(five)[-1]


def test_an_objection_on_the_page(pages, five):
    first = now(five)[0]["id"]
    say = {"text": "Rather not"}
    assert pages.http.post(f"/api/questions/{first}/objection", json=say).is_success
    refused(pages.http.post(f"/api/questions/{first}/objection", json={"text": " "}), 400, "Write")
    refused(pages.http.post("/api/questions/999/objection", json=say), 400, "no such")
    assert "You see it differently:</strong> Rather not" in pages.get(
        "/needs"
    )  # Its round is still open.


def test_a_cards_page_keeps_every_round(pages, five):
    page = pages.get()
    assert 'id="round"' in page and "With the lead: 2 questions" in page
    for n in (2, 3, 4, 5):
        operator_says(five, n, device="iPhone, Safari")
    five.tick()
    turn(five, "And matte?\n\n### Question 1: Matte?\nRecommended: Yes")
    pages.look()
    page = pages.get()
    earlier = page.partition("Earlier questions")[2]
    assert "You, on iPhone, Safari" in earlier and "The lead" in earlier and "Matte?" in page
    assert "spec, round 1: 5 questions" in earlier and "Matte?" not in earlier


def test_nothing_in_a_question_acts_on_a_page(talking):  # noqa: F811
    closed, bad = f"{HOSTILE}```", "<script>x</script><img src=x onerror=x>[a](javascript:x)"
    turn(
        talking,
        f"{closed}\n\n### Question 1: {bad}\nFor: operator, {bad}\nRecommended: {bad} one\n"
        f"Choices:\n- {bad}: {bad}\n- \"'>{bad}\n\n{closed}\n\n"
        f"### Question 2: {bad}\nRecommended: {bad}",
    )
    first, second = now(talking)
    assert not first["whole"]
    questions.pass_on(talking.path, first, HOSTILE, bad, [f"A{bad}: {bad}", "B"])
    questions.answer_as_lead(talking.path, second, HOSTILE, HOSTILE, HOSTILE, talking.clock())
    questions.object_to(talking.path, second["id"], HOSTILE, talking.clock())
    pages = Pages(talking)
    fragments = [pages.server.fragment("needs"), pages.server.fragment("card", "1")]
    shown = (first["id"], questions.version(now(talking)[0]))
    questions.answer_as_operator(talking.path, *shown, None, HOSTILE, bad, talking.clock())
    talking.tick()
    turn(talking, "### Question 1: More?\nRecommended: Yes")
    pages.look()
    fragments += [pages.server.fragment("needs"), pages.server.fragment("card", "1")]
    for html in [*fragments, pages.server.fragment("board")]:
        assert "<script" not in html and "<img" not in html
        assert not re.findall(r'href="\s*(?:javascript|data|vbscript):', html, re.I)
        tags = Seen(html).tags
        assert not [name for _, given in tags for name in dict(given) if name.startswith("on")]


# The commands.


@pytest.fixture
def here(tmp_path, monkeypatch, five):
    """The project's folder, with the round of five in its state."""
    path = tmp_path / "p" / "tasks.yaml"
    path.parent.mkdir()
    path.write_text(EXAMPLE.read_text())
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.chdir(path.parent)
    state = state_file(load_project(Path("tasks.yaml")))
    about = {"card": "1", "card_title": "It", "card_url": "url", "attempt": "a", "step": "spec"}
    about |= {"thread": "id", "link": "link", "turn": "t"}
    questions.ask(state, about, questions.read(FIVE), datetime.now(UTC), True)
    return state


def t3rig(monkeypatch, *args, typed=""):
    monkeypatch.setattr("sys.stdin", io.StringIO(typed))
    return main([str(arg) for arg in args])


def test_the_commands(here, monkeypatch, capsys):
    def rows():
        return questions.of_round(here, "1", "a", "t")

    assert t3rig(monkeypatch, "answer", "#1", 1, "--because", "docs/x.md", "--accept") == 0
    assert t3rig(monkeypatch, "answer", 1, 2, "--because", "x", typed="Green\n") == 0
    assert t3rig(monkeypatch, "answer", 1, 4, "--because", "x", "--accept") == 1
    assert "pass it on" in capsys.readouterr().err
    said = ("--said", "no, never")
    assert t3rig(monkeypatch, "answer", 1, 4, "--because", "T3", "--accept", *said) == 0
    assert t3rig(monkeypatch, "pass-on", 1, 3, "--recommend", "No", typed="Hm") == 0
    assert t3rig(monkeypatch, "pass-on", 1, 5) == 1
    assert "--choice" in capsys.readouterr().err
    choices = ("--choice", "Yes, very: it wakes people", "--choice", "No")
    assert t3rig(monkeypatch, "pass-on", 1, 5, *choices) == 0
    assert [row["answer"] for row in rows()] == ["Yes", "Green", None, "No", None]
    assert {row["answered_by"] for row in rows() if row["answered"]} == {"lead"}
    assert (rows()[2]["note"], rows()[2]["lead_recommended"]) == ("Hm", "No")
    capsys.readouterr()
    assert t3rig(monkeypatch, "questions") == 0 and t3rig(monkeypatch, "questions", 1) == 0
    out = capsys.readouterr().out
    for text in ("Question 5: Loud?", "with the operator: the lead passed it on", "no, never"):
        assert text.casefold() in out.casefold()
    assert t3rig(monkeypatch, "answer", 1, 9, "--because", "x", typed="y") == 1
    assert "no question 9" in capsys.readouterr().err
    assert t3rig(monkeypatch, "answer", 2, 1, "--because", "x", typed="y") == 1
    assert "no open questions" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        t3rig(monkeypatch, "answer", 1, 3, typed="y")  # How does the lead know?


def test_a_command_reaches_the_running_t3rig_soon(five):
    server = BoardServer(five, 3600)
    with TestClient(create_app(server), base_url="http://127.0.0.1"):
        until(lambda: server.checked)
        for n in range(1, 6):
            lead_says(five, n, said="x")
        until(lambda: messages(five))
    assert state(five) == "running"


def until(holds, seconds=10):
    end = time.monotonic() + seconds
    while not holds():
        assert time.monotonic() < end
        time.sleep(0.05)


# Waiting for a card isn't a question.


def test_waiting_for_a_card_isnt_a_question(talking):  # noqa: F811
    tasks = talking.project.tasks
    waits = replace(tasks["spec"], waits=True)
    talking.project = replace(talking.project, tasks=tasks | {"spec": waits})
    talking.runs["1"]["role"]["waits"] = True  # As if it could when the step started.
    rows = talking.board.rows
    rows["2"] = replace(rows["1"], id="2", state="review", title="Other")
    turn(talking, "It comes after that one.\nT3RIG WAIT #2")
    pages = Pages(talking)
    assert pages.card()["need"] == "" and pages.card()["waiting_for"] == ["#2"]
    assert "Title" not in pages.get("/needs") and "Waiting for #2" in pages.get("/board")
    rows["2"] = replace(rows["2"], state="done")
    talking.tick()
    assert len(talking.t3.launched) == 2 and not talking.runs["1"].get("children")


def test_a_check_before_the_build_can_wait_and_isnt_the_builder():
    project = load_project(EXAMPLE)
    tasks = project.tasks
    build = replace(tasks["implement"], returns_to=None)
    check = replace(build, name="ready-check", waits=True)
    flow = next(iter(project.workflows.values()))
    flows = {
        "both": replace(flow, steps=("ready-check", "implement"), then=None),
        "plan": replace(flow, steps=("ready-check",), then=None),
        "reviewed": replace(flow, steps=("ready-check", "implement", "review"), then=None),
    }
    project = replace(
        project,
        tasks=tasks | {"ready-check": check, "implement": build},
        workflows=flows,
        merge_requests=True,
    )
    assert project.builder(flows["both"]) == 1
    assert [project.place_from(flow) for flow in flows.values()] == [1, None, 1]


def test_questions_go_on_to_the_operator_when_the_lead_stops_leading(five):
    lead_file(five.path).unlink()
    five.tick()
    assert {row["holder_why"] for row in now(five)} == {"alone"}
