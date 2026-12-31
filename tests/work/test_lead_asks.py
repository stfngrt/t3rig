"""The lead's own questions: from `t3rig ask` to the operator's answer in the lead's thread."""

import io
import os
import re
import subprocess
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from shutil import copytree

import jinja2
import pytest
from fastapi.testclient import TestClient

from t3rig.cli import main
from t3rig.pages import app, page
from t3rig.pages.app import create_app
from t3rig.pages.page import BoardServer
from t3rig.pages.paper import gather
from t3rig.pages.snapshot import summary
from t3rig.services.boards import Missing
from t3rig.store.state import save_state
from t3rig.work import questions
from t3rig.work.pause import pause
from t3rig.work.scheduler import lead_file
from tests.pages.test_cards import Pages
from tests.pages.test_markdown import HOSTILE
from tests.work.test_asking import FIVE, Stopped, answer, lead_says, now, state
from tests.work.test_scheduler import again, led, runner, speccing, to_lead  # noqa: F401
from tests.work.test_talks import talking, turn  # noqa: F401

MERGE = """The checks passed, and I read the diff.

### Question 1: May I merge pull request 7 at commit abc1234?
For: operator, it goes live
Recommended: Yes. I tried it.
Choices:
- Yes: it goes live at once
- No: it goes back to its builder

### Question 2: Which name?
Recommended: Board
Choices:
- Board
- Desk"""


def ask(rig, card="", text=MERGE, placed=True):
    about = {"card": card, "card_title": "Title" if card else "", "thread": "lead"}
    about |= {"card_url": "url" if card else ""}
    return questions.ask_as_lead(
        rig.path, about, questions.read_own(text), placed, rig.clock().astimezone(UTC)
    )


def says(rig, row, choice="Yes", text="", device=None):
    seen = questions.version(row)
    questions.answer_as_operator(rig.path, row["id"], seen, choice, text, device, rig.clock())


def answers(rig):
    return [text for text in to_lead(rig) if "the operator's answers" in text]


def put(rig, **fields):
    rig.board.rows["1"] = replace(rig.board.rows["1"], **fields)


# On its way.


def test_the_answers_go_to_the_lead_once_all_are_there(led):  # noqa: F811
    one, two = ask(led)
    led.tick()
    says(led, one, "Yes", "But only today.\n### Question 2: Which name?", "iPhone, Safari")
    led.tick()
    assert not answers(led)
    says(led, two, "Desk")
    led.tick()
    (told,) = answers(led)
    assert f"`t3rig questions --id {one['id']}`" in told and "never a yes by itself" in told
    assert "May I merge pull request 7 at commit abc1234?" in told
    assert "> Yes\n>\n> But only today.\n> ### Question 2" in told  # Can't pass for another one.
    assert "on iPhone, Safari." in told and "> Desk" in told and "on this computer" in told
    led.tick()
    again(led).tick()
    assert len(answers(led)) == 1


def test_no_poll_ends_a_question_of_the_leads(talking):  # noqa: F811
    turn(talking, FIVE)
    ask(talking, "1")
    ask(talking)
    talking.tick()
    talking.tick()
    assert len(questions.lead_open(talking.path)) == 2
    assert {row["holder"] for row in now(talking)} == {"lead"}


def test_a_question_never_holds_up_its_card_and_nothing_else_answers_it(talking):  # noqa: F811
    ask(talking, "1")
    turn(talking, FIVE)
    for number in range(1, 6):
        lead_says(talking, number, said="x")
    talking.board.comment("1", "Yes to everything")
    talking.tick()
    assert state(talking) == "running" and len(questions.lead_open(talking.path)) == 1
    talking.t3.put("", threadId=talking.runs["1"]["thread"], status="running")
    talking.tick()
    assert len(questions.lead_open(talking.path)) == 1


def test_withdrawing(led):  # noqa: F811
    one, two = ask(led)
    questions.withdraw(led.path, one["id"], led.clock())
    with pytest.raises(questions.Taken, match="isn't asked any more"):
        says(led, one)
    says(led, two, "Desk", device="iPad")
    with pytest.raises(questions.TaskError, match="answered by the operator on iPad already"):
        questions.withdraw(led.path, two["id"], led.clock())
    led.tick()
    (told,) = answers(led)
    assert "Withdrawn, without an answer." in told and "> Desk" in told
    for row in ask(led):
        questions.withdraw(led.path, row["id"], led.clock())
    led.tick()
    assert len(answers(led)) == 1 and not questions.lead_rounds(led.path)


@pytest.mark.parametrize("before", [False, True])
def test_answers_wait_for_the_next_lead(led, before):  # noqa: F811
    rows = ask(led)
    if before:
        lead_file(led.path).unlink()
    else:  # T3 fails, and then there's no lead any more.
        led.t3.threads = [t for t in led.t3.threads if t["threadId"] != "lead"]
    for row in rows:
        says(led, row, "Yes")
    pause(led.path, "by a test")  # That holds up no answer.
    led.tick()
    lead_file(led.path).unlink(missing_ok=True)
    led = again(led)
    led.tick()
    led.t3.put("new", threadId="new")
    save_state(lead_file(led.path), {"thread": "new"})
    led.tick()
    led.tick()
    assert len([text for tid, text in led.t3.sent if tid == "new" and "answers" in text]) == 1


@pytest.mark.parametrize("where", ["note_sending", "send", "lead_has"])
@pytest.mark.parametrize("does", [False, True])
def test_a_stop_on_the_way_sends_each_answer_once(led, monkeypatch, where, does):  # noqa: F811
    """`does`: t3rig stops after this part was done, else before it."""
    send = led.t3.send

    def sends(tid, text):  # As in the real T3, a message can be read back.
        send(tid, text)
        led.t3.say(tid, text, role="user")

    monkeypatch.setattr(led.t3, "send", sends)
    owner = led.t3 if where == "send" else questions
    real = getattr(owner, where)

    def stops(*args):
        if does:
            real(*args)
        raise Stopped

    for row in ask(led):
        says(led, row, "Yes")
    with monkeypatch.context() as patch:
        patch.setattr(owner, where, stops)
        with pytest.raises(Stopped):
            led.tick()
    for n in range(50):  # The lead works on meanwhile.
        led.t3.say("lead", f"Step {n}")
    led = again(led)
    led.tick()
    led.tick()
    assert len(answers(led)) == 1


# The card it's about.


def test_a_question_about_a_card_ends_with_it(led):  # noqa: F811
    def open_after(polls=1, **fields):
        put(led, state="approve")
        rows = ask(led, "1")
        led.tick()
        put(led, **fields)
        for _ in range(polls):
            led.tick()
        found = len(questions.lead_open(led.path))
        for row in rows if found else []:
            questions.withdraw(led.path, row["id"], led.clock())
        return found

    assert open_after(state="done") == 0
    assert open_after(state=None) == 0
    assert open_after(state=None, conflict=("Ready", "Done")) == 1
    put(led, conflict=())
    assert open_after(state="blocked") == 1
    ask(led, "1")
    kept = led.board.rows.pop("1")
    led.tick()  # Paging can skip a card.
    assert questions.lead_open(led.path)
    led.board.rows["1"] = kept
    led.tick()
    del led.board.rows["1"]
    led.tick()
    assert questions.lead_open(led.path)
    led.tick()
    assert not questions.lead_open(led.path) and not answers(led)


def test_a_card_that_never_started_hasnt_ended(led):  # noqa: F811
    put(led, state=None)
    one, two = ask(led, "1", placed=False)
    led.tick()
    led.tick()
    says(led, one)
    assert questions.lead_open(led.path)
    put(led, state="blocked")
    led.tick()
    put(led, state=None)
    led.tick()
    assert not questions.lead_open(led.path)
    (told,) = answers(led)
    assert "about card #1. url" in told and "Withdrawn" in told and "> Yes" in told


# The pages.


def test_a_question_without_a_card_is_an_entry_of_its_own(led):  # noqa: F811
    led.tick()
    pages = Pages(led)
    assert "Nothing needs you right now" in pages.get("/needs")
    one, _ = ask(led, text=MERGE.replace("The checks passed", f"{HOSTILE}```\n"))
    shown = pages.get("/needs")
    assert "The lead asks you 2 questions" in shown and "From the lead: it goes live." in shown
    assert "What the lead wrote before its questions" in shown and "<script>" not in shown
    assert "Nothing needs you" not in shown
    assert ">1</b>" in pages.server.fragment("badge")
    assert "2 questions" in pages.server.fragment("asks")
    assert "The lead asks you 2 questions" in pages.server.fragment("summary")
    assert "All clear" not in pages.server.fragment("summary")
    assert answer(pages, {"id": one["id"], "choice": "Yes"}).json()["sent"] == [one["id"]]
    assert "You answered 1 other" in pages.get("/needs")
    assert "1 question" in pages.server.fragment("asks")


def test_a_question_about_a_card_is_with_what_else_it_needs(talking):  # noqa: F811
    turn(talking, FIVE)
    pages = Pages(talking)
    ask(talking, "1")
    card = pages.card()
    assert card["need"] == "The lead asks you 2 questions" and not card["waits"]
    assert ">1</b>" in pages.server.fragment("badge")
    assert "2 questions" in pages.server.fragment("asks")
    assert "1 card needs you" in pages.server.fragment("summary")
    shown = pages.get()
    assert "May I merge" in shown and "With the lead: 5 questions" in shown
    assert "Earlier questions" not in shown and "waits for an answer" in shown
    questions.pass_on(talking.path, now(talking)[0], "", "")
    assert pages.card()["need"] == "The lead asks you 2 questions. Its agent asks you 1 question"
    assert "3 questions" in pages.server.fragment("asks")
    assert pages.get("/needs").count('data-unit="1"') == 1
    for row in questions.lead_open(talking.path)[0]:
        says(talking, row, "Yes")
    earlier = pages.get().partition("Earlier questions")[2]
    assert "From the lead, round 1: 2 questions" in earlier


def test_a_card_that_only_waits_needs_the_operator_for_the_leads_question(led):  # noqa: F811
    led.tick()
    pages = Pages(led)
    assert pages.card()["need"] == ""
    ask(led, "1")
    assert pages.card()["need"] == "The lead asks you 2 questions"
    ask(led, "9")  # Not on the board, or not yet.
    assert "#9 Title" in pages.get("/needs") and ">2</b>" in pages.server.fragment("badge")


def test_the_paper_names_the_leads_questions(led):  # noqa: F811
    led.project = replace(led.project, merge_requests=False)
    facts = gather(led, datetime.now(UTC))
    assert facts["figures"][3] == [0, "card needs you", "cards need you"]
    ask(led)
    facts = gather(led, datetime.now(UTC))
    assert facts["figures"][3] == [1, "thing needs you", "things need you"]
    assert facts["needs"][0]["title"] == "The lead asks you 2 questions"


def test_a_board_without_the_leads_questions_has_a_summary():
    names = ("running", "review", "ready")
    assert summary({"columns": [{"state": x, "cards": []} for x in names]})[0] == "All clear"


def test_a_running_t3rig_keeps_the_pages_it_started_with(runner, tmp_path, monkeypatch):  # noqa: F811
    """While going live, the main folder has the next version's files before t3rig restarts."""
    copy = tmp_path / "copy"
    copytree(Path(page.__file__).parent, copy)
    loader = jinja2.FileSystemLoader(copy / "templates")
    monkeypatch.setattr(page, "PackageLoader", lambda *_: loader)
    monkeypatch.setattr(app, "__file__", str(copy / "app.py"))
    http = TestClient(create_app(BoardServer(runner, 30)), base_url="http://127.0.0.1")
    before = {name: http.get(f"/static/{name}").text for name in ("page.css", "questions.js")}
    files = [*(copy / "templates").rglob("*.*"), *(copy / "static").rglob("*.*")]
    for path in files:
        path.write_text("{{ 1|no_such_filter }}")
    assert "Needs you" in http.get("/needs").text and http.get("/settings").status_code == 200
    for name, text in before.items():
        found = http.get(f"/static/{name}")
        assert found.text == text and len(text) > 1000
        tag = {"If-None-Match": found.headers["etag"]}
        assert http.get(f"/static/{name}", headers=tag).status_code == 304
    assert http.get("/static/page.css").headers["content-type"].startswith("text/css")
    assert "javascript" in http.get("/static/app.js").headers["content-type"]
    assert http.get("/static/../page.py").status_code == 404


# The commands.


@pytest.fixture
def t3rig(talking, tmp_path, monkeypatch, capsys):  # noqa: F811
    """Runs a command in the lead's thread, on the rig's own state and board."""
    path = tmp_path / "tasks.yaml"
    monkeypatch.setattr("t3rig.cli.state_file", lambda project: talking.path)
    service = type("Fake", (), {"connect": lambda self, config: talking.board})()
    monkeypatch.setattr("t3rig.cli.TRACKERS", {"gitlab": service, "github": service})

    def card(card_id):
        if card_id not in ("1", "3"):  # 3 is closed.
            raise Missing(card_id)
        return talking.board.rows["1"]

    monkeypatch.setattr(talking.board, "card", card, raising=False)

    def run(*args, typed="", thread="lead", code=0):
        monkeypatch.setattr("sys.stdin", io.StringIO(typed))
        monkeypatch.setenv("T3CODE_THREAD_ID", thread)
        assert main([*map(str, args), "--project", str(path)]) == code
        said = capsys.readouterr()
        return said.err if code else said.out

    return run


def test_ask_look_answer_and_withdraw(t3rig, talking):  # noqa: F811
    said = t3rig("ask", "--card", "#1", typed=MERGE)
    one, two = map(int, re.findall(r"has the id (\d+)", said))
    says(talking, questions.round_with(talking.path, one)[0], device="iPhone")
    shown = t3rig("questions", "--id", two)
    assert t3rig("questions", 1) == shown == t3rig("questions")
    for text in ("From the lead, round 1. url", f"Id: {two}", "Answered by the operator on iPhone"):
        assert text in shown
    for text in ("- No: it goes back to its builder", "> Yes", "Open. With the operator."):
        assert text in shown
    assert "answered by the operator" in t3rig("withdraw", one, code=1)
    assert "is withdrawn: Which name?" in t3rig("withdraw", two)
    assert "any more" in t3rig("withdraw", two, code=1)
    assert "no question with the id 99" in t3rig("withdraw", 99, code=1)
    assert "No questions are open" in t3rig("questions")
    assert "Withdrawn, and never answered." in t3rig("questions", "--id", one)
    t3rig("ask", typed=MERGE)
    assert "About no card" in t3rig("questions")


def test_the_two_kinds_of_questions_stay_apart(t3rig, talking):  # noqa: F811
    turn(talking, FIVE)
    t3rig("ask", "--card", "1", typed=MERGE)
    shown = t3rig("questions", 1)
    assert "Blue?" in shown and "May I merge" in shown
    t3rig("answer", 1, 1, "--because", "docs", "--accept")
    assert now(talking)[0]["answered_by"] == "lead"
    agents = now(talking)[1]["id"]
    assert "is an agent's" in t3rig("withdraw", agents, code=1)
    for number in range(2, 6):
        lead_says(talking, number, said="x")
    for command in (("answer", 1, 1, "--because", "x"), ("pass-on", 1, 1)):
        assert "only for the operator to answer" in t3rig(*command, typed="Yes", code=1)
    assert all(row["open"] for row in questions.lead_open(talking.path)[0])


def test_only_the_lead_asks_and_only_about_an_open_card(t3rig, talking):  # noqa: F811
    for command in (("ask",), ("withdraw", 1)):
        assert "only the project's lead" in t3rig(*command, typed=MERGE, thread="other", code=1)
    assert "no card #7" in t3rig("ask", "--card", "7", typed=MERGE, code=1)
    assert "#3 is closed" in t3rig("ask", "--card", "3", typed=MERGE, code=1)
    put(talking, state="done")
    assert "#1 is done" in t3rig("ask", "--card", "1", typed=MERGE, code=1)
    put(talking, state=None)
    t3rig("ask", "--card", "1", typed=MERGE)
    talking.tick()
    assert questions.lead_open(talking.path)
    lead_file(talking.path).unlink()
    assert "has no lead" in t3rig("ask", typed=MERGE, code=1)


UNFIT = [
    (("Recommended: Board\n", ""), "isn't in the form"),
    (("- Desk", ""), "question 2 has 1 choices"),
    (("- Board\n- Desk", "- Board\n- Desk\n- C\n- D\n- E"), "question 2 has 5 choices"),
    (("Choices:\n- Board\n- Desk", ""), "question 2 has no choices"),
    (("Recommended: Board", "Recommended: Table"), "recommends none of its choices"),
    (("Which name", "Which name " * 40), "more than 300"),
    (("The checks", "x" * 40_000), "a round can have 40,000"),
    ((MERGE, "May I merge?"), "isn't in the form"),
    ((MERGE, ""), "on stdin"),
]


def test_a_question_the_operator_cant_pick_from_isnt_asked(t3rig, talking):  # noqa: F811
    for change, why in UNFIT:
        assert why in t3rig("ask", typed=MERGE.replace(*change), code=1)
        assert not questions.lead_open(talking.path), why


def test_accept_refuses_a_text_instead_of_dropping_it(t3rig, talking):  # noqa: F811
    turn(talking, FIVE)
    command = ("answer", 1, 1, "--because", "docs", "--accept")
    assert "would be lost" in t3rig(*command, typed="Green", code=1)
    assert now(talking)[0]["open"]
    t3rig(*command, typed="\n")
    assert now(talking)[0]["answer"] == "Yes"


@pytest.mark.parametrize(("typed", "found"), [(None, ""), ("Green", "Green")])
def test_a_text_is_noticed_without_waiting_for_the_end_of_stdin(typed, found):
    """None and a text: stdin stays open after it, as with some agents' shells."""
    code = "from t3rig.cli import typed_beside; print(typed_beside())"
    reading, writing = os.pipe()
    try:
        os.write(writing, (typed or "").encode())
        began = time.monotonic()
        said = subprocess.run(
            [sys.executable, "-c", code], stdin=reading, capture_output=True, timeout=20
        )
        assert said.stdout.decode().strip() == found, said.stderr
        assert time.monotonic() - began < 15
    finally:
        os.close(reading)
        os.close(writing)
