"""A card's own page, answering it there and on "Needs you", and the order of that page."""

import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from test_markdown import HOSTILE, TAGS, Seen
from test_merge_requests import build, git, merge, replace_scheduler, reply, rig, worktree  # noqa: F401
from test_paper import TODAY, desk, finished, story, words, write  # noqa: F401
from test_places import ready
from test_scheduler import runner, speccing  # noqa: F401
from test_talks import talking, thread, to, turn  # noqa: F401

from t3rig.boards import BoardConfig, TrackerError
from t3rig.moves import ACCEPT, MAX_ANSWER, written
from t3rig.page import BoardServer, create_app, waited
from t3rig.project import GoLive
from t3rig.scheduler import HANDOVER, ORIGINAL, QUESTIONS, unmarked
from t3rig.services.gitlab import without_quick_actions
from t3rig.snapshot import in_order
from t3rig.t3 import T3Error
from t3rig.threads import TaskError

HEADERS = {"X-T3rig": "1"}


class Pages:
    """A browser on t3rig's pages, which answers what they showed last."""

    def __init__(self, scheduler):
        self.rig, self.server = scheduler, BoardServer(scheduler, 30)
        app = create_app(self.server)
        self.http = TestClient(app, base_url="http://127.0.0.1", headers=HEADERS)
        self.look()

    def look(self):
        self.rig.cards = {card.id: card for card in self.rig.board.cards()}
        self.server.show()

    def card(self, card="1"):
        cards = [c for column in self.server.shown()[0]["columns"] for c in column["cards"]]
        return next(c for c in cards if c["id"] == card)

    def get(self, path="/cards/1"):
        return self.http.get(path).text.partition("<main>")[2]

    def send(self, text="", accept=False, key=None, card="1"):
        key = key or self.card(card)["stop"]["key"]
        body = {"key": key, "text": text, "accept": accept}
        return self.http.post(f"/api/cards/{card}/answer", json=body)

    def notes(self, card="1"):
        return self.rig.board.notes[card]

    def state(self, card="1"):
        return self.rig.board.rows[card].state


@pytest.fixture
def asked(talking):  # noqa: F811
    turn(talking, "1. **Blue?** Yes: it matches.")
    return Pages(talking)


def refused(response, status, *words):
    assert response.status_code == status, response.text
    assert all(word in response.json()["detail"] for word in words), response.text


# The page.


def test_a_card_can_be_read_on_its_page(asked):
    asked.rig.board.rows["1"] = replace(
        asked.rig.board.rows["1"], body=f"## Why\nIt's *dull*.\n{ORIGINAL}", url="http://b/1"
    )
    asked.look()
    page = asked.get()
    assert "Title" in page and "Needs answer" in page and "workflow::spec" in page
    assert "<em>dull</em>" in page and "t3rig: original" not in page
    assert 'href="http://b/1"' in page and f'href="{asked.rig.runs["1"]["link"]}"' in page
    assert re.search(r"spec</a> <span>waits for your answer", page)
    assert re.search(r"challenge <span>comes next", page)
    assert "<strong>Blue?</strong>" in page
    comments = asked.http.get("/cards/1/comments").text
    assert comments.index("user comment") < comments.index("<strong>Blue?</strong>")
    assert "question round" not in comments and 'href="http://b/1#note_' in comments


def test_the_tracker_is_asked_for_comments_only_by_their_own_request(asked, monkeypatch):
    def broken(card_id):
        raise TrackerError("offline <b>")

    monkeypatch.setattr(asked.rig.board, "comments", broken)
    asked.server.show()
    assert "Title" in asked.get() and "Title" in asked.server.fragment("card", "1")
    said = asked.http.get("/cards/1/comments")
    assert said.status_code == 200 and "offline &lt;b&gt;" in said.text


def test_a_card_that_isnt_on_the_board(asked):
    asked.server.checked = "2026-12-29T10:00:00+00:00"
    page = asked.http.get("/cards/7%3Cb%3E")
    assert page.status_code == 404 and "7&lt;b&gt; isn’t on the board" in page.text
    assert asked.http.get("/cards/7/comments").status_code == 404
    asked.rig.board.rows.clear()
    asked.look()
    assert asked.http.get("/cards/1").status_code == 404
    assert "any more" in asked.server.fragment("card", "1")  # For a page that's still open.


def test_nothing_in_a_card_acts_on_the_page(talking):  # noqa: F811
    turn(talking, HOSTILE)
    pages = Pages(talking)
    rows = talking.board.rows
    rows["1"] = replace(rows["1"], body=HOSTILE, title="<script>t</script>")
    pages.notes().append(HOSTILE)
    pages.look()
    comments = pages.http.get("/cards/1/comments").text
    seen = Seen(comments)
    assert seen.balanced and {tag for tag, _ in seen.tags} <= TAGS | {"div"}
    for html in (comments, pages.server.fragment("card", "1"), pages.server.fragment("needs")):
        assert "still code" in html and "<script" not in html and "<img" not in html
        assert "hx-post=&quot;" in html and "<button data-approve" not in html
        hrefs = re.findall(r'href="([^"]*)"', html)
        assert not [h for h in hrefs if re.match(r"(?i)\s*(javascript|data|vbscript):", h)]


def test_the_pages_link_to_the_cards_page(asked, rig):  # noqa: F811
    for path in ("/board", "/needs"):
        assert 'href="/cards/1"' in asked.get(path)
    build(rig)
    rig.board.merge_requests = lambda: [
        replace(
            rig.board.requests["issue-1"],
            title="It",
            branch="issue-1",
            opened="2026-12-01T10:00:00Z",
        )
    ]
    pages = Pages(rig)
    pages.server.look_up()
    page = pages.get("/merge-requests")
    assert '<a href="/cards/1">Card #1</a>' in page and 'href="https://gitlab.example/mr/1"' in page


def test_the_paper_links_closed_cards_to_the_tracker(desk):  # noqa: F811
    finished(desk, "9", 2)
    finished(desk, "2", 2)
    write(desk, words(story(about=["#9", "#2"]), briefs=[{"about": ["#1"], "text": "Queued"}]))
    pages = Pages(desk)
    page = pages.get(f"/paper/{TODAY}/1")
    assert 'href="http://b/9"' in page and 'href="/cards/2"' in page
    front = pages.get("/")
    assert '<a href="/cards/1">Queued' in front and '<a href="/cards/2">Stuck one' in front


# Answering.


def test_a_question_round_is_answered_from_the_page(asked):
    for page in (asked.get(), asked.get("/needs")):
        assert "<strong>Blue?</strong>" in page and "<textarea" in page
        assert "Accept all recommended answers" in page and asked.card()["stop"]["key"] in page
    response = asked.send("Green, please.\n\n- and dark")
    assert response.status_code == 200 and "Ready" in response.text
    assert asked.notes()[-1] == "Green, please.\n\n- and dark" and asked.state() == "ready"
    asked.rig.tick()
    tid, text = asked.rig.t3.sent[-1]
    assert tid == thread(asked.rig) and "Green, please." in text
    assert asked.state() == "running"


def test_accept_all_moves_the_card_without_a_comment(asked):
    before = asked.notes().copy()
    assert asked.send(accept=True).status_code == 200
    assert asked.notes() == before and asked.state() == "ready"
    asked.rig.tick()
    assert "go with your recommended answers" in asked.rig.t3.sent[-1][1]


def test_accept_all_after_a_comment_says_so(asked):
    asked.notes().append("2: no.\n\n🤖 Claude, the lead")
    asked.rig.board.fail = True
    refused(asked.send(accept=True), 502, "isn't posted twice")
    asked.rig.board.fail = False
    assert asked.send(accept=True).status_code == 200
    assert asked.notes()[-2:] == ["2: no.\n\n🤖 Claude, the lead", ACCEPT]
    asked.rig.tick()
    assert "2: no." in asked.rig.t3.sent[-1][1] and ACCEPT in asked.rig.t3.sent[-1][1]


def test_an_outdated_question_is_refused(asked):
    old = asked.card()["stop"]["key"]
    to(asked.rig, "ready")  # The lead answered.
    refused(asked.send("Green", key=old), 409, "moved to Ready", "Nothing was posted")
    asked.rig.tick()
    refused(asked.send("Green", key=old), 409, "In progress")
    turn(asked.rig, "2. Dark?")
    asked.look()
    for accept in (False, True):
        text = "" if accept else "Green"
        refused(asked.send(text, accept, key=old), 409, "newer", "Nothing was posted")
    assert asked.state() == "blocked" and "Green" not in asked.notes()
    assert asked.send("Yes, dark").status_code == 200


def test_an_answer_in_t3_counts_before_the_next_poll(asked):
    asked.rig.t3.put("test", threadId=thread(asked.rig), status="running")
    refused(asked.send("Green"), 409, "answered in T3")
    asked.rig.t3.put("test", threadId=thread(asked.rig), status="completed")
    asked.rig.t3.say(thread(asked.rig), "2. Dark?")
    refused(asked.send(accept=True), 409, "answered in T3")
    assert "Green" not in asked.notes() and asked.state() == "blocked"


def test_a_failed_move_doesnt_post_twice(asked):
    asked.rig.board.fail = True
    refused(asked.send("Green"), 502, "Your comment is on #1", "offline", "isn't posted twice")
    assert asked.notes().count("Green") == 1 and asked.state() == "blocked"
    asked.rig.board.fail = False
    assert asked.send("Green").status_code == 200
    assert asked.notes().count("Green") == 1 and asked.state() == "ready"


def test_a_tracker_that_cant_be_reached_is_said_in_plain_words(asked, monkeypatch):
    def broken(*args):
        raise TrackerError("`glab api` exited 1: offline")

    def said(**answer):
        response = asked.send(**answer)
        assert response.status_code == 502
        plain, _, error = response.json()["detail"].partition(" The error: ")
        assert plain.startswith("GitLab can't be reached, or it refused. ")
        assert error == "`glab api` exited 1: offline"
        return plain

    for method in ("cards", "comments"):  # Both before anything is posted.
        with monkeypatch.context() as patch:
            patch.setattr(asked.rig.board, method, broken)
            plain = said(text="Green")
            assert "nothing was posted now" in plain and "still in the box" in plain
            assert "text" not in said(accept=True)  # The box is empty.
    with monkeypatch.context() as patch:
        patch.setattr(asked.rig.board, "comment", broken)
        plain = said(text="Green")
        assert "This may not have been posted" in plain and "still in the box" in plain
        assert "nothing was posted" not in plain.lower()
    assert "Green" not in asked.notes() and asked.state() == "blocked"
    with monkeypatch.context() as patch:
        patch.setattr(asked.rig.board, "move", broken)
        plain = said(text="Green")
        assert "Your comment is on #1" in plain and "still in the box" in plain
        assert "nothing was posted" not in plain.lower()


def test_t3_that_cant_be_reached_is_named(asked, monkeypatch):
    def broken(*args):
        raise T3Error("`thread show` exited 1: offline")

    monkeypatch.setattr(asked.rig, "still_asks", broken)
    refused(asked.send("Green"), 502, "T3 can't be reached", "nothing was posted now", "in the box")


def test_a_problem_of_t3rigs_own_isnt_blamed_on_a_service(asked, monkeypatch):
    def broken(*args, **kwargs):
        raise TaskError("can't use the database /x/tasks.db: database is locked")

    monkeypatch.setattr(asked.rig.history, "read", broken)
    key = "any"  # The page showed one before the database failed.
    response = asked.send("Green", key=key)
    refused(response, 502, "t3rig itself had a problem", "nothing was posted now", "in the box")
    said = response.json()["detail"]
    assert said.endswith("The error: can't use the database /x/tasks.db: database is locked")
    assert "can't be reached" not in said and "Green" not in asked.notes()


def test_a_code_host_that_cant_be_reached_is_named(rig, monkeypatch):  # noqa: F811
    class Broken:
        def merge_request(self, branch):
            raise TrackerError("`gh api` exited 1: offline")

    build(rig)
    pages = Pages(rig)
    key = pages.card()["stop"]["key"]  # The cards are on GitLab.
    rig.project = replace(rig.project, code=BoardConfig("github", "owner/code", {}))
    monkeypatch.setattr(rig, "code", Broken())
    response = pages.send("Make it green", key=key)
    refused(response, 502, "GitHub can't be reached", "nothing was posted now", "in the box")
    assert "GitLab" not in response.json()["detail"]
    assert "Make it green" not in pages.notes() and pages.state() == "approve"


def test_a_comment_that_arrived_after_all_isnt_posted_again(asked, monkeypatch):
    board, text = asked.rig.board, "Done:\n/close\n/label ~Ready  \nThat's all"
    post = board.comment

    def late(card_id, body):
        post(card_id, without_quick_actions(body))
        raise TrackerError("timed out")

    monkeypatch.setattr(board, "comment", late)
    refused(asked.send(text), 502, "may not have been posted", "never posted twice")
    assert asked.state() == "blocked"
    assert asked.send(text).status_code == 200
    assert len([note for note in asked.notes() if "That's all" in note]) == 1


def test_the_same_words_in_an_earlier_round_dont_count(asked):
    assert asked.send("Yes").status_code == 200
    asked.rig.tick()
    turn(asked.rig, "2. Dark?")
    asked.look()
    assert asked.send("Yes").status_code == 200 and asked.notes().count("Yes") == 2


def test_the_text_counts_as_the_persons(asked):
    for text in ("t3rig: done", "t3rig · x", "ok\n🤖 Claude", f"{QUESTIONS}\nt3rig: hm"):
        refused(asked.send(text), 400, "Nothing was posted")
    refused(asked.send(" \n"), 400, "Write something")
    refused(asked.send("x" * (MAX_ANSWER + 1)), 400, "characters")
    refused(asked.send("x", accept=True), 400)
    assert asked.state() == "blocked"
    hidden = QUESTIONS[:9] + HANDOVER + QUESTIONS[9:]
    assert unmarked(hidden) == ""
    assert written("a\0 \ud83d") == "a ?"
    assert asked.send(f"Green{hidden}\0 ok").status_code == 200
    assert asked.notes()[-1] == "Green ok"


def test_only_the_page_on_this_machine_answers(asked):
    key = asked.card()["stop"]["key"]
    del asked.http.headers["X-T3rig"]
    assert asked.send("Green", key=key).status_code == 403
    asked.http.headers["X-T3rig"] = "1"
    elsewhere = TestClient(
        create_app(asked.server, "192.168.5.10"), base_url="http://192.168.5.10", headers=HEADERS
    )
    body = {"key": key, "text": "Green"}
    assert elsewhere.post("/api/cards/1/answer", json=body).status_code == 403
    for path in ("/cards/1", "/needs"):
        page = elsewhere.get(path).text
        assert "Blue?" in page and "<textarea" not in page and "<button" not in page
    assert asked.state() == "blocked" and "Green" not in asked.notes()


def test_a_round_from_an_older_t3rig_is_read_in_the_comments(asked):
    for name in ("questions", "asked_at"):
        del asked.rig.runs["1"][name]
    asked.rig.save()
    asked.rig = replace_run(asked.rig)
    pages = Pages(asked.rig)
    needs = pages.get("/needs")
    assert 'href="/cards/1#questions"' in needs and "<textarea" not in needs
    assert "It has waited" not in needs
    page = pages.get()
    assert 'href="#questions"' in page and "<textarea" in page
    said = pages.http.get("/cards/1/comments").text
    assert "Blue?" in said.partition('id="questions"')[2].partition("</li>")[0]
    assert pages.send("Green").status_code == 200


def replace_run(scheduler):
    return type(scheduler)(scheduler.project, scheduler.board, scheduler.t3, scheduler.path)


def test_a_card_that_stopped_otherwise_has_a_box_but_no_accept(talking):  # noqa: F811
    turn(talking, "I need a key.\nT3RIG BLOCKED")
    pages = Pages(talking)
    for page in (pages.get(), pages.get("/needs")):
        assert "I need a key." in page and "<textarea" in page and "data-accept" not in page
    refused(pages.send(accept=True), 400, "no recommended answers")
    old = pages.card()["stop"]["key"]
    assert pages.send("Here it is").status_code == 200
    talking.tick()
    assert "Here it is" in talking.t3.sent[-1][1]
    turn(talking, "And another.\nT3RIG BLOCKED")
    pages.look()
    refused(pages.send("Here it is", key=old), 409, "moved on")
    assert pages.send("Here it is").status_code == 200
    assert pages.notes().count("Here it is") == 2


def test_a_finished_spec_is_read_and_approved_on_its_page(talking):  # noqa: F811
    turn(talking, "## Intent\nDark *blue*\nT3RIG DONE")
    talking.tick()
    turn(talking, "clear\nT3RIG DONE")
    pages = Pages(talking)
    page = pages.get()
    assert "Dark <em>blue</em>" in page and "Approve this spec" in page
    assert "<textarea" not in page and "<code>workflow::spec</code>" in page
    refused(pages.send("Change it"), 400, "would approve")
    old = pages.card()["stop"]["key"]
    rows = talking.board.rows
    rows["1"] = replace(rows["1"], body="Something else")
    refused(pages.send(accept=True, key=old), 409)
    assert pages.state() == "blocked"
    pages.look()
    assert pages.send(accept=True).status_code == 200 and pages.state() == "ready"


def test_a_card_without_a_known_workflow_has_a_box(runner):  # noqa: F811
    rows = runner.board.rows
    rows["1"] = replace(rows["1"], labels=frozenset({"workflow::nowhere"}))
    runner.tick()
    pages = Pages(runner)
    assert pages.card()["stop"]["kind"] == "stopped" and not pages.card()["stop"]["since"]
    assert "<textarea" in pages.get()


def test_a_card_in_approve_is_sent_back_with_changes(rig):  # noqa: F811
    build(rig)
    pages = Pages(rig)
    page = pages.get()
    assert "Send back with changes" in page and 'href="https://gitlab.example/mr/1"' in page
    assert "<textarea" not in pages.get("/needs")
    assert pages.send("Make it green").status_code == 200
    rig.tick()
    tid, text = [x for x in rig.t3.sent if x[0] != "lead"][-1]
    assert "Make it green" in text and rig.board.rows["1"].state == "running"


@pytest.mark.parametrize("comments", [False, True])
def test_a_card_in_approve_points_to_the_button_only_where_it_is(rig, comments):  # noqa: F811
    build(rig)
    rig.board.requests["issue-1"] = replace(
        rig.board.requests["issue-1"],
        **{"branch": "issue-1", "opened": "2026-12-01T10:00:00Z"},
        **{"comments": comments, "mergeable": not comments},
    )
    rig.board.merge_requests = lambda: list(rig.board.requests.values())
    pages = Pages(rig)
    pages.server.look_up()
    by_hand, below = "move the card to Ready", "send it back with changes below"
    page = pages.get()
    assert below in page and by_hand not in page and "Send back with changes" in page
    for path in ("/needs", "/board", "/merge-requests"):  # No such button there.
        assert by_hand in pages.get(path) and below not in pages.get(path)
    pages.server.editable = False
    assert by_hand in pages.get() and below not in pages.get()


def test_a_card_whose_merge_request_was_closed_points_to_the_button(rig):  # noqa: F811
    build(rig)
    rig.board.requests["issue-1"] = replace(rig.board.requests["issue-1"], state="closed")
    rig.tick()
    pages = Pages(rig)
    pages.server.look_up()
    closed = "closed without merging: reopen it, or "
    assert f"{closed}send it back with changes below" in pages.get()
    assert f"{closed}move the card" in pages.get("/needs")  # No such button there.
    assert pages.send("Make it green").status_code == 200 and pages.state() == "ready"


def test_a_merged_card_isnt_sent_back(rig):  # noqa: F811
    build(rig)
    pages = Pages(rig)
    key = pages.card()["stop"]["key"]
    merge(rig)
    refused(pages.send("Make it green"), 409, "merged")
    rig.runs["1"]["live"] = {"phase": "queued", "at": "2026-12-29T10:00:00+00:00"}
    refused(pages.send("Make it green", key=key), 409)
    assert "Make it green" not in pages.notes() and pages.state() == "approve"


def test_a_failed_go_live_is_tried_again_without_a_comment(rig):  # noqa: F811
    rig.project = replace(rig.project, go_live=GoLive("false"))
    build(rig)
    merge(rig)
    rig.tick()
    pages = Pages(rig)
    assert pages.state() == "blocked" and "No agent reads the comment" in pages.get()
    before = pages.notes().copy()
    assert pages.send().status_code == 200
    assert pages.notes() == before and pages.state() == "ready"


# The order of "Needs you".


def test_what_holds_up_others_comes_first(rig):  # noqa: F811
    build(rig, request=False)
    pages = Pages(rig)
    assert not pages.card()["to_approve"] and "<textarea" in pages.get()  # It's no spec.
    assert "Holding up" not in pages.get("/needs")  # Nobody waits for its place.
    ready(rig, "2", "3")
    rig.board.rows["3"] = replace(rig.board.rows["3"], state="blocked", title="Third")
    rig.board.rows["1"] = replace(rig.board.rows["1"], title="First")
    rig.tick()
    pages.look()
    needs = pages.get("/needs")
    order = [needs.index(x) for x in ("Holding up other cards", "First", "The rest", "Third")]
    assert order == sorted(order)
    assert "It has waited less than a minute" in needs[order[1] : order[2]]
    assert "It has waited" not in needs[order[3] :]  # t3rig doesn't know since when.


def test_the_longest_wait_comes_first():
    def card(name, since, **more):
        stop = {"since": since} if since else None
        return {"id": name, "need": "x", "waits": False, "holds_up": False, "stop": stop} | more

    cards = [
        card("unknown", None),
        card("late", "2026-12-29T10:00:00+00:00"),
        card("early", "2026-12-28T10:00:00+00:00"),
        card("tests", "2026-12-01T10:00:00+00:00", waits=True, holds_up=True),
        card("holds", "2026-12-29T11:00:00+00:00", holds_up=True),
        card("fine", None, need=""),
    ]
    found = in_order({"columns": [{"cards": cards}]})
    assert {name: [c["id"] for c in group] for name, group in found.items()} == {
        "holding": ["holds"],
        "rest": ["early", "late", "unknown"],
        "waiting": ["tests"],
    }
    assert re.fullmatch(r"It has waited \d+ d", waited("2025-12-01T10:00:00+00:00"))
