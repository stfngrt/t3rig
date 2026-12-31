"""What's recorded as a decision, the lead's commands for it, and the page "Decisions"."""

import re
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta

import pytest

from t3rig.config.project import GoLive
from t3rig.pages import decisions as shown
from t3rig.services.boards import TrackerError
from t3rig.store import decisions
from t3rig.store.state import database
from t3rig.t3.threads import TaskError
from t3rig.work import questions
from tests.pages.test_cards import Pages, refused
from tests.pages.test_markdown import HOSTILE, Seen
from tests.work.test_asking import (  # noqa: F401
    answer,
    five,
    lead_says,
    now,
    operator_says,
    pages,
)
from tests.work.test_lead_asks import says, t3rig  # noqa: F401
from tests.work.test_merge_requests import build, rig  # noqa: F401
from tests.work.test_scheduler import runner, speccing  # noqa: F401
from tests.work.test_talks import talking, turn  # noqa: F401


def every(rig):  # noqa: F811
    """All decisions, the first one first."""
    found = shown.views(rig.path, decisions.read(rig.path))
    return sorted(found, key=lambda d: d["id"])


def said(rig):  # noqa: F811
    return [(d["whose"], d["asked"], d["what"]) for d in every(rig)]


def decide(rig, what="Blue it is", words="blue", **more):  # noqa: F811
    return decisions.write(rig.path, rig.clock(), what, words, **more)


def list_of(pages, query=""):  # noqa: F811
    return re.findall(r'<li id="(D\d+)"', pages.http.get(f"/decisions{query}").text)


# Recorded by itself.


def test_each_answer_is_one_decision(pages, five):  # noqa: F811
    two = {"id": now(five)[1]["id"], "choice": "Yes", "text": "but\nsoon"}
    assert answer(pages, two).json()["sent"]
    # Sent once more, as after an answer that didn't arrive: the page still shows what it had.
    assert pages.http.post("/api/questions/answers", json={"answers": [two]}).json()["sent"]
    assert answer(pages, {"id": two["id"], "text": "No"}).json()["refused"]
    assert said(five) == [("lead", "Blue?", "Yes"), ("operator", "Dark?", "Yes – but\nsoon")]
    first, second = every(five)
    assert first["because"] == "docs/x.md" and first["how"] == "Answered by the lead"
    assert [x["taken"] for x in second["options"]] == [True, False]


def test_an_objection_replaces_the_leads(pages, five):  # noqa: F811
    first = now(five)[0]["id"]
    for _ in range(2):
        assert pages.http.post(
            f"/api/questions/{first}/objection", json={"text": "Rather not"}
        ).is_success
    assert said(five) == [("lead", "Blue?", "Yes"), ("operator", "Blue?", "Rather not")]
    old, new = every(five)
    assert (old["replaced_by"], new["replaces"]) == (new["id"], old["id"])
    page = pages.get("/decisions/1")
    assert 'href="/decisions/2"' in page and "I see it differently" not in page
    assert 'href="/decisions/1"' in pages.get("/decisions/2")


@pytest.mark.parametrize("by", ["t3", "comment"])
def test_an_answer_elsewhere_waits_for_its_words(five, by):  # noqa: F811
    ids = [row["id"] for row in now(five)]
    for _ in range(2):
        questions.settle(five.path, ids[:2], by, five.clock())
    where = {"t3": "Answered in T3", "comment": "Answered in a comment"}[by]
    assert [(d["what"], d["missing"]) for d in every(five)] == [("", where)] * 2
    assert f"{where}. The lead hasn’t written it down yet" in Pages(five).get("/decisions")
    about = {"because": "it matches", "question": ids[1], "thread": "https://t3/x"}
    assert decide(five, **about) == decide(five, **about) == 2
    d = every(five)[1]
    assert (d["asked"], d["what"], d["said"]) == ("Dark?", "Blue it is", "blue")
    assert (d["because"], d["missing"], d["thread"]) == ("it matches", "", "https://t3/x")
    with pytest.raises(TaskError, match="already, as D2"):
        decide(five, "Another", question=ids[1])
    lead_says(five, 3)
    for question in ids[2:4]:  # The lead's own answer, and an open one.
        with pytest.raises(TaskError, match="nothing to fill in"):
            decide(five, question=question)
    assert len(every(five)) == 3


def test_a_spec_is_approved_once(talking):  # noqa: F811
    turn(talking, "Dark *blue*\nT3RIG DONE")
    talking.tick()
    turn(talking, "clear\nT3RIG DONE")
    pages = Pages(talking)  # noqa: F811
    key = pages.card()["stop"]["key"]
    move, talking.board.move = talking.board.move, broken
    assert pages.send(accept=True).status_code == 502 and not every(talking)
    talking.board.move = move
    assert pages.send(accept=True, key=key).is_success
    assert pages.send(accept=True, key=key).status_code == 409
    assert said(talking) == [("operator", "The spec: Title", "Approved")]
    assert every(talking)[0]["thread"] and "Approved" in pages.get()


def broken(*args):
    raise TrackerError("offline")


def test_moves_to_ready(runner):  # noqa: F811
    pages = Pages(runner)  # noqa: F811

    def move(origin, to):
        runner.board.rows["1"] = replace(runner.board.rows["1"], state=origin or None)
        body = {"from": origin, "to": to}
        assert pages.http.post("/api/cards/1/move", json=body).is_success

    for origin, to in (("", "done"), ("ready", ""), ("ready", "ready"), ("done", "blocked")):
        move(origin, to)
    assert not every(runner)
    for origin in ("", "blocked", "done"):
        move(origin, "ready")
    assert [d["what"] for d in every(runner)] == ["Approved", "Go on", "Start again"]


def test_what_a_stopped_card_is_told(talking):  # noqa: F811
    turn(talking, "**Blue?**\nT3RIG BLOCKED")
    pages = Pages(talking)  # noqa: F811
    assert pages.send("Green, see\nhttps://x.invalid/1").is_success
    assert said(talking) == [("operator", "Title", "Green, see\nhttps://x.invalid/1")]
    assert 'href="https://x.invalid/1"' in pages.get("/decisions")


def test_going_live_again_decides_nothing_but_a_no_does(rig):  # noqa: F811
    build(rig)
    pages = Pages(rig)  # noqa: F811
    move = {"from": "approve", "to": "ready"}
    assert pages.http.post("/api/cards/1/move", json=move).is_success
    rig.board.rows["1"] = replace(rig.board.rows["1"], state="approve")
    pages.look()
    assert pages.send("Make it green").is_success
    about = ("operator", "The merge request: Title")
    assert said(rig) == [(*about, "Sent back"), (*about, "Make it green")]
    rig.project = replace(rig.project, go_live=GoLive("false"))
    rig.runs["1"] |= {"state": "blocked", "live": {"phase": "failed", "at": "2026-12-29T10:00Z"}}
    rig.board.rows["1"] = replace(rig.board.rows["1"], state="blocked")
    pages.look()
    assert pages.send("Now").is_success
    assert len(every(rig)) == 2


def test_a_replaced_answer_takes_no_objection(pages, five):  # noqa: F811
    first = now(five)[0]["id"]
    assert decide(five, replaces=1) == 2
    page = pages.get("/cards/1")
    assert f'data-object="{first}"' not in page and "Replaced by" in page
    path = f"/api/questions/{first}/objection"
    refused(pages.http.post(path, json={"text": "No"}), 400, "D2 has replaced this answer")
    assert len(every(five)) == 2
    with database(five.path) as db:  # An older t3rig still takes one.
        db.execute("UPDATE questions SET objection = 'No', objected = '2027' WHERE id = ?", [first])
    decisions.fill(five.path)
    assert [d["replaced_by"] for d in every(five)] == [2, 3, None]


def test_an_answer_to_the_lead_links_to_its_thread(t3rig, talking):  # noqa: F811
    end = "https://t3/threads/env/"
    with database(talking.path) as db:
        db.execute("INSERT INTO steps (thread, link) VALUES ('mcp:1', ?)", [f"{end}mcp%3A1"])
    t3rig("ask", typed="### Question 1: Which name?\nRecommended: Board\nChoices:\n- Board\n- Desk")
    [[row]] = questions.lead_open(talking.path)
    with database(talking.path) as db:
        db.execute("UPDATE questions SET thread = 'mcp:2'")
    says(talking, row, "Board")
    assert every(talking)[0]["thread"] == f"{end}mcp%3A2"


def test_the_text_of_a_question_is_kept_with_its_answer(t3rig, talking):  # noqa: F811
    turn(talking, "### Question 1: Matte?\nRecommended: Yes\n\nOnly if it's **raining**.")
    says(talking, now(talking)[0], None, "Yes, see https://x.invalid/1")
    assert "raining" in t3rig("decisions", "D1") and "D1," in t3rig("decisions", "raining")
    assert "<strong>raining</strong>" in Pages(talking).get("/decisions/1")


def test_a_long_question_not_in_the_form_is_kept_whole(t3rig, talking):  # noqa: F811
    turn(talking, f"Shall I? {'Well. ' * 80}Only if it's raining.")
    [row] = now(talking)
    says(talking, row, None, "Yes")
    assert (
        row["whole"]
        and "raining" in t3rig("decisions", "D1")
        and "D1," in t3rig("decisions", "raining")
    )


# What was there before.


def test_the_start_fills_in_what_has_no_decision(five):  # noqa: F811
    for number in (3, 1):
        five.moment(five, 1)
        lead_says(five, number)
    five.moment(five, 1)
    questions.object_to(five.path, now(five)[2]["id"], "No", five.clock())
    five.moment(five, 1)
    operator_says(five, 4)
    wanted = said(five)
    with database(five.path) as db:  # As a t3rig without decisions leaves it.
        db.execute("DROP TABLE decisions")
        db.execute("PRAGMA user_version = 1")
    for _ in range(2):
        decisions.fill(five.path)
        assert said(five) == wanted and [d["id"] for d in every(five)] == [1, 2, 3, 4]
    assert every(five)[2]["replaces"] == 1
    with closing(sqlite3.connect(five.path.with_suffix(".db"))) as db, db:  # The version before.
        fields = "answer = 'Yes', answered_by = 'operator', how = 'page', answered = '2027'"
        db.execute(f"UPDATE questions SET {fields} WHERE number = 5")
    decisions.fill(five.path)
    assert said(five) == [*wanted, ("operator", "Loud?", "Yes")]


# What the lead wrote down.


def test_correct_and_remove(pages, five):  # noqa: F811
    ids = [row["id"] for row in now(five)]
    questions.settle(five.path, ids[1:2], "t3", five.clock())
    assert decide(five, question=ids[1], replaces=1) == 2 and decide(five, "Another") == 3
    say = {"text": "Dark\nblue"}
    row = pages.http.post("/api/decisions/2/correct", json=say)
    assert row.text.strip().startswith('<li id="D2"') and every(five)[1]["what"] == "Dark blue"
    refused(pages.http.post("/api/decisions/2/correct", json={"text": " "}), 400, "Write")
    for number, why in ((1, "recorded by itself"), (9, "no decision")):
        refused(pages.http.post(f"/api/decisions/{number}/correct", json=say), 400, why)
        refused(pages.http.post(f"/api/decisions/{number}/remove"), 400, why)
    for number in (2, 3):
        assert pages.http.post(f"/api/decisions/{number}/remove").is_success
    decisions.fill(five.path)
    assert list_of(pages) == ["D1"] and not every(five)[0]["replaced_by"]
    assert "D3 was removed" in pages.get("/decisions/3") and "Another" not in str(
        decisions.one(five.path, 3)
    )
    with pytest.raises(TaskError, match="D2 was removed"):
        decide(five, question=ids[1])
    with pytest.raises(TaskError, match="D3 was removed"):  # The same command once more.
        decide(five, "Another")
    assert decide(five) == 4
    for number in (9, 0, -1, 2**63, 10**40):
        assert pages.http.get(f"/decisions/{number}").status_code == 404


def test_two_cant_replace_each_other(five):  # noqa: F811
    ids = [row["id"] for row in now(five)]
    questions.settle(five.path, ids[1:3], "t3", five.clock())
    for replaces in (1, 2):
        with pytest.raises(TaskError, match="D1 can only replace an earlier"):
            decide(five, question=ids[1], replaces=replaces)
    assert decide(five, question=ids[2], replaces=1) == 2
    assert [d["replaced_by"] for d in every(five)] == [2, None]


def test_many_decisions_are_read_quickly(five):  # noqa: F811
    with database(five.path) as db:
        plan = str(db.execute(f"EXPLAIN QUERY PLAN {decisions.EVERY}").fetchall())
    assert "decisions_by_replaced" in plan


def test_the_commands(t3rig, talking):  # noqa: F811
    blue = ("decide", "Blue it is", "--said", "blue, I'd say")
    assert "only the project's lead" in t3rig(*blue, thread="other", code=1)
    assert not every(talking)
    assert t3rig(*blue, "--card", "#1") == t3rig(*blue, "--card", 1) == "D1\n"
    assert t3rig("decide", "Green", "--said", "no, green", "--replaces", "d1") == "D2\n"
    for args, why in {
        ("--replaces", "D1"): "replaced by D2 already",
        ("--replaces", "D8"): "no decision D8",
        ("--replaces", f"D{2**63}"): "no decision",
        ("--replaces", "blue"): "such as D12",
        ("--card", "99"): "no card #99",
        ("--question", "99"): "no question",
        ("--thread", "javascript:x"): "whole link",
    }.items():
        assert why in t3rig("decide", "Red", "--said", "red", *args, code=1), args
    out = t3rig("decisions")
    assert out.index("D2, ") < out.index("D1, ") and "Replaced by D2." in out
    assert t3rig("decisions", "--card", 1) == t3rig("decisions", "blue") == t3rig("decisions", "#1")
    assert "In their words: blue, I'd say" in t3rig("decisions", "D1")
    assert "no decision D7" in t3rig("decisions", "D7", code=1)
    turn(talking, "### Question 1: Matte?\nRecommended: Yes")
    [row] = now(talking)
    questions.settle(talking.path, [row["id"]], "t3", talking.clock())
    assert f"Question id: {row['id']}" in t3rig("decisions", "matte")


# The page.


def test_search_filter_and_parts(pages, five):  # noqa: F811
    at = five.clock()
    link = "https://gitlab.com/a/b/-/work_items/64"
    decide(five, f"Merge {link}", "yes", card=("64", "A boathouse"))
    for number in range(60):
        decisions.write(five.path, at + timedelta(minutes=number), f"Number {number}.", "yes")
    assert (
        list_of(pages, "?q=D2") == list_of(pages, "?q=%2364") == list_of(pages, "?q=BOAT") == ["D2"]
    )
    page = pages.http.get("/decisions?q=D2").text
    assert "<b>Merge work_items/64</b>" in page and f'href="{link}"' in page
    assert list_of(pages, "?by=lead") == ["D1"] and list_of(pages, "?by=me")[0] == "D62"
    first = pages.http.get("/decisions/list")
    ids = re.findall(r'<li id="(D\d+)"', first.text)
    assert len(ids) == 50 and 'id="count-all" hx-swap-oob="true">62<' in first.text
    more = re.search(r'hx-get="([^"]+)"', first.text)[1].replace("&amp;", "&")
    decisions.write(five.path, at + timedelta(hours=2), "Meanwhile", "yes")
    rest = pages.http.get(more.replace("shown=1", "shown=50"))
    ids += re.findall(r'<li id="(D\d+)"', rest.text)
    assert sorted(ids, key=lambda i: int(i[1:])) == [f"D{n}" for n in range(1, 63)]
    assert rest.headers["HX-Replace-Url"] == "/decisions?shown=63"
    assert "No decision has “nothing-like-it”" in pages.get("/decisions?q=nothing-like-it")


def test_nothing_in_a_decision_acts_on_a_page(five):  # noqa: F811
    bad = f"<script>x</script>[a](javascript:x) {HOSTILE}"
    lead_says(five, 1, bad, bad)
    questions.object_to(five.path, now(five)[0]["id"], bad, five.clock())
    decide(five, bad, f"{bad} https://x.invalid/said", because=bad, card=("1", bad))
    assert 'href="https://x.invalid/said"' in Pages(five).get("/decisions/3")
    pages = Pages(five)  # noqa: F811
    for path in ("/decisions", "/decisions/1", "/cards/1"):
        html = pages.get(path)
        assert "<script" not in html and "<img" not in html, path
        assert not re.findall(r'href="\s*(?:javascript|data|vbscript):', html, re.I)
        named = [name for _, given in Seen(html).tags for name in dict(given)]
        assert not [name for name in named if name.startswith("on")]
