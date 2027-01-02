"""A card's own page, answering it there and on "Needs you", and the order of that page."""

import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from t3rig.config.project import GoLive
from t3rig.pages.app import create_app
from t3rig.pages.moves import MAX_ANSWER, written
from t3rig.pages.page import BoardServer, waited
from t3rig.pages.snapshot import in_order
from t3rig.services.boards import BoardConfig, TrackerError
from t3rig.services.gitlab import without_quick_actions
from t3rig.store.decisions import read
from t3rig.t3.threads import TaskError
from t3rig.work.prompts import HANDOVER, ORIGINAL, QUESTIONS, unmarked
from tests.pages.test_markdown import HOSTILE, TAGS, Seen
from tests.pages.test_paper import TODAY, desk, finished, story, words, write  # noqa: F401
from tests.work.test_merge_requests import (  # noqa: F401
    build,
    git,
    merge,
    replace_scheduler,
    reply,
    rig,
    worktree,
)
from tests.work.test_places import ready
from tests.work.test_scheduler import runner, speccing  # noqa: F401
from tests.work.test_talks import talking, thread, to, turn  # noqa: F401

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
def asked(speccing):  # noqa: F811
    """An open question round, with the operator: there's no lead."""
    speccing.tick()
    turn(speccing, "1. **Blue?** Yes: it matches.")
    return Pages(speccing)


@pytest.fixture
def stopped(talking):  # noqa: F811
    turn(talking, "**Blue?**\nT3RIG BLOCKED")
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


def test_a_stopped_card_is_answered_from_the_page(stopped):
    for page in (stopped.get(), stopped.get("/needs")):
        assert "<strong>Blue?</strong>" in page and "<textarea" in page
        assert stopped.card()["stop"]["key"] in page
    response = stopped.send("Green, please.\n\n- and dark")
    assert response.status_code == 200 and "Ready" in response.text
    assert stopped.notes()[-1] == "Green, please.\n\n- and dark" and stopped.state() == "ready"
    stopped.rig.tick()
    tid, text = stopped.rig.t3.sent[-1]
    assert tid == thread(stopped.rig) and "Green, please." in text
    assert stopped.state() == "running"


def test_an_outdated_question_is_refused(stopped):
    old = stopped.card()["stop"]["key"]
    to(stopped.rig, "ready")  # The lead answered.
    refused(stopped.send("Green", key=old), 409, "moved to Ready", "Nothing was posted")
    stopped.rig.tick()
    refused(stopped.send("Green", key=old), 409, "In progress")
    turn(stopped.rig, "2. Dark?")
    stopped.look()
    for accept in (False, True):
        text = "" if accept else "Green"
        refused(stopped.send(text, accept, key=old), 409, "newer", "Nothing was posted")
    assert stopped.state() == "blocked" and "Green" not in stopped.notes()


def test_a_failed_move_doesnt_post_twice(stopped):
    stopped.rig.board.fail = True
    refused(stopped.send("Green"), 502, "Your comment is on #1", "offline", "isn't posted twice")
    assert stopped.notes().count("Green") == 1 and stopped.state() == "blocked"
    stopped.rig.board.fail = False
    assert stopped.send("Green").status_code == 200
    assert stopped.notes().count("Green") == 1 and stopped.state() == "ready"


def test_a_tracker_that_cant_be_reached_is_said_in_plain_words(stopped, monkeypatch):
    def broken(*args):
        raise TrackerError("`glab api` exited 1: offline")

    def said(**answer):
        response = stopped.send(**answer)
        assert response.status_code == 502
        plain, _, error = response.json()["detail"].partition(" The error: ")
        assert plain.startswith("GitLab can't be reached, or it refused. ")
        assert error == "`glab api` exited 1: offline"
        return plain

    for method in ("cards", "comments"):  # Both before anything is posted.
        with monkeypatch.context() as patch:
            patch.setattr(stopped.rig.board, method, broken)
            plain = said(text="Green")
            assert "nothing was posted now" in plain and "still in the box" in plain
            if method == "cards":
                assert "text" not in said(accept=True)  # The box is empty.
    with monkeypatch.context() as patch:
        patch.setattr(stopped.rig.board, "comment", broken)
        plain = said(text="Green")
        assert "This may not have been posted" in plain and "still in the box" in plain
        assert "nothing was posted" not in plain.lower()
    assert "Green" not in stopped.notes() and stopped.state() == "blocked"
    with monkeypatch.context() as patch:
        patch.setattr(stopped.rig.board, "move", broken)
        plain = said(text="Green")
        assert "Your comment is on #1" in plain and "still in the box" in plain
        assert "nothing was posted" not in plain.lower()


def test_a_problem_of_t3rigs_own_isnt_blamed_on_a_service(stopped, monkeypatch):
    def broken(*args, **kwargs):
        raise TaskError("can't use the database /x/tasks.db: database is locked")

    monkeypatch.setattr(stopped.rig.history, "read", broken)
    key = "any"  # The page showed one before the database failed.
    response = stopped.send("Green", key=key)
    refused(response, 502, "t3rig itself had a problem", "nothing was posted now", "in the box")
    said = response.json()["detail"]
    assert said.endswith("The error: can't use the database /x/tasks.db: database is locked")
    assert "can't be reached" not in said and "Green" not in stopped.notes()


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


def test_a_comment_that_arrived_after_all_isnt_posted_again(stopped, monkeypatch):
    board, text = stopped.rig.board, "Done:\n/close\n/label ~Ready  \nThat's all"
    post = board.comment

    def late(card_id, body):
        post(card_id, without_quick_actions(body))
        raise TrackerError("timed out")

    monkeypatch.setattr(board, "stored", without_quick_actions)
    monkeypatch.setattr(board, "comment", late)
    refused(stopped.send(text), 502, "may not have been posted", "never posted twice")
    assert stopped.state() == "blocked"
    assert stopped.send(text).status_code == 200
    assert len([note for note in stopped.notes() if "That's all" in note]) == 1


def test_the_same_words_in_an_earlier_round_dont_count(stopped):
    assert stopped.send("Yes").status_code == 200
    stopped.rig.tick()
    turn(stopped.rig, "Dark?\nT3RIG BLOCKED")
    stopped.look()
    assert stopped.send("Yes").status_code == 200 and stopped.notes().count("Yes") == 2


def test_the_text_counts_as_the_persons(stopped):
    for text in ("t3rig: done", "t3rig · x", "ok\n🤖 Claude", f"{QUESTIONS}\nt3rig: hm"):
        refused(stopped.send(text), 400, "Nothing was posted")
    refused(stopped.send(" \n"), 400, "Write something")
    refused(stopped.send("x" * (MAX_ANSWER + 1)), 400, "characters")
    refused(stopped.send("x", accept=True), 400)
    assert stopped.state() == "blocked"
    hidden = QUESTIONS[:9] + HANDOVER + QUESTIONS[9:]
    assert unmarked(hidden) == ""
    assert written("a\0 \ud83d") == "a ?"
    assert stopped.send(f"Green{hidden}\0 ok").status_code == 200
    assert stopped.notes()[-1] == "Green ok"


def test_only_t3rigs_own_page_answers(stopped):
    key = stopped.card()["stop"]["key"]
    del stopped.http.headers["X-T3rig"]
    assert stopped.send("Green", key=key).status_code == 403
    assert stopped.state() == "blocked" and "Green" not in stopped.notes()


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
    assert "What should change" in page and "Nothing gets built" in page
    refused(pages.send("Change it", accept=True), 400, "doesn't send your text")
    refused(pages.send(" "), 400, "Write something")
    assert pages.state() == "blocked" and "Change it" not in pages.notes()
    old = pages.card()["stop"]["key"]
    rows = talking.board.rows
    rows["1"] = replace(rows["1"], body="Something else")
    refused(pages.send(accept=True, key=old), 409)
    assert pages.state() == "blocked"
    pages.look()
    assert pages.send(accept=True).status_code == 200 and pages.state() == "ready"


@pytest.fixture
def spec(talking):  # noqa: F811
    """A finished spec that waits for a yes."""
    turn(talking, "## Intent\nDark blue\nT3RIG DONE")
    talking.tick()
    turn(talking, "clear\nT3RIG DONE")
    pages = Pages(talking)
    assert pages.rig.board.rows["1"].labels == {"workflow::change"}
    return pages


def decided(pages):
    return [(d["about"], d["what"], d["said"]) for d in read(pages.rig.path, "1")]


def to_its_author(pages, text):
    """The next poll has the spec rewritten, with this in mind, and nothing is built."""
    assert pages.state() == "ready" and pages.notes().count(text) == 1
    assert pages.rig.board.rows["1"].labels == {"workflow::spec"}
    before = len(pages.rig.t3.launched)
    pages.look()
    assert pages.card()["starts"] == "Goes back to its author"
    pages.rig.tick()
    assert pages.rig.runs["1"]["steps"][pages.rig.runs["1"]["step"]] == "spec"
    assert len(pages.rig.t3.launched) == before + 1  # A new thread.
    sent = pages.rig.t3.sent[-1][1]
    assert all(part in sent for part in (text, "Dark blue", "my idea"))


def test_a_spec_sent_back_goes_to_its_author(spec):
    response = spec.send("Make it green")
    assert response.status_code == 200 and "for the spec’s author" in response.text
    to_its_author(spec, "Make it green")
    assert decided(spec) == [("The spec: Title", "", "Make it green")]


@pytest.mark.parametrize("step", ["update", "comment", "move"])
@pytest.mark.parametrize("arrived", [False, True])
def test_a_spec_isnt_built_when_sending_it_back_fails_halfway(spec, monkeypatch, step, arrived):
    board, key = spec.rig.board, spec.card()["stop"]["key"]
    real = getattr(board, step)

    def failing(*args, **kwargs):
        if arrived:
            real(*args, **kwargs)
        raise TrackerError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(board, step, failing)
        response = spec.send("Make it green")
    if (step, arrived) == ("move", True):  # The board says that it worked.
        assert response.status_code == 200 and "for the spec’s author" in response.text
        assert decided(spec) == [("The spec: Title", "", "Make it green")]
        return to_its_author(spec, "Make it green")
    refused(response, 502, "offline", "still in the box")
    assert spec.state() == "blocked"
    spec.rig.tick()
    assert not spec.rig.runs and not decided(spec)
    spec.look()
    if step != "update" or arrived:  # Its author's label is back, so there's no yes to give.
        assert "data-accept" not in spec.get() and not spec.card()["to_approve"]
        refused(spec.send(accept=True), 409, "can't be approved")
    assert spec.send("Make it green", key=key).status_code == 200
    to_its_author(spec, "Make it green")


@pytest.mark.parametrize("polled", [False, True])
def test_a_move_that_worked_unheard_is_decided_once_the_board_can_be_read(
    spec, monkeypatch, polled
):
    board, key = spec.rig.board, spec.card()["stop"]["key"]
    real = board.move

    def offline(*_):
        raise TrackerError("offline")

    def failing(card, state):
        real(card, state)
        patch.setattr(board, "cards", offline)
        raise TrackerError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(board, "move", failing)
        refused(spec.send("Make it green"), 502, "offline", "still in the box")
        spec.server.step()
    assert not decided(spec)
    if polled:
        spec.server.step()
        assert decided(spec) == [("The spec: Title", "", "Make it green")]
    response = spec.send("Make it green", key=key)
    assert response.status_code == 200 and "for the spec’s author" in response.text
    assert decided(spec) == [("The spec: Title", "", "Make it green")]
    assert spec.notes().count("Make it green") == 1
    refused(spec.send("Make it blue", key=key), 409)


def test_a_move_that_failed_isnt_said_to_have_worked(spec, monkeypatch):
    key, rows = spec.card()["stop"]["key"], spec.rig.board.rows

    def refusing(*_):
        raise TrackerError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(spec.rig.board, "move", refusing)
        refused(spec.send("Make it green"), 502)
    rows["1"] = replace(rows["1"], state=None)  # By hand, in the tracker.
    refused(spec.send("Make it green", key=key), 409, "has moved to Not started")
    assert not decided(spec)


def test_a_comment_with_the_same_words_isnt_the_same_text(spec):
    spec.rig.board.comment("1", "- Green\n- Dry")
    assert spec.send("- Green\n  - Dry").status_code == 200
    assert "- Green\n  - Dry" in spec.notes()


@pytest.mark.parametrize("labels", [{"workflow::spec"}, {"workflow::spec", "workflow::change"}])
def test_a_spec_whose_label_was_changed_back_by_hand_isnt_approved(spec, labels):
    shown, rows = spec.card()["stop"]["key"], spec.rig.board.rows
    assert "data-approve" in spec.server.fragment("board")
    rows["1"] = replace(rows["1"], labels=frozenset(labels))
    move = {"from": "blocked", "to": "ready", "approve": True}  # The board is out of date.
    refused(spec.http.post("/api/cards/1/move", json=move), 409, "workflow::spec")
    refused(spec.send(accept=True, key=shown), 409, "workflow::spec")
    assert spec.state() == "blocked"
    spec.look()
    for name in ("board", "panel", "card"):
        html = spec.server.fragment(name, "1")
        assert "data-approve" not in html and "data-accept" not in html
    assert "say what should change" in spec.get("/needs") and "The spec" in spec.get()
    if len(labels) == 1:  # As the card's last comment says: a comment, and then the move.
        assert spec.http.post("/api/cards/1/move", json=move | {"approve": False}).is_success
        assert decided(spec) == [("The spec: Title", "Sent back", "")]
    else:
        assert spec.send("Make it green").status_code == 200
        to_its_author(spec, "Make it green")


def test_a_spec_whose_author_is_gone_stays(spec):
    flows = {k: v for k, v in spec.rig.project.workflows.items() if k != "spec"}
    spec.rig.project = replace(spec.rig.project, workflows=flows)
    spec.look()
    refused(spec.send("Make it green"), 409, "gone from tasks.yaml")
    assert spec.state() == "blocked" and "Make it green" not in spec.notes()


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
