"""The copies of finished cards and merge requests, and the pages that show them."""

import json
import re
import sqlite3
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from t3rig.pages.app import create_app
from t3rig.pages.done import PART, cards, excerpt, folded, search
from t3rig.pages.page import BoardServer
from t3rig.pages.paper import read_edition, save_edition
from t3rig.services.boards import Card, Missing, TrackerError
from t3rig.store.finished import GONE, HOW, fill, keep_filling, put, rows
from t3rig.store.state import INSERT_STEP, REPLACE_STEP, History, database, identify, row
from t3rig.t3.t3 import T3Error
from t3rig.work.prompts import ORIGINAL
from tests.pages.test_cards import Pages
from tests.pages.test_markdown import HOSTILE, TAGS, Seen
from tests.pages.test_merges import done, lives, request, says  # noqa: F401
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

URL = "https://gitlab.example/mr/1"


def kept(rig, card="1"):  # noqa: F811
    with database(rig.path) as db:
        found = rows(db, "SELECT * FROM finished_cards WHERE card = ?", [card])
    return found[0] if found else None


def kept_requests(rig):  # noqa: F811
    with database(rig.path) as db:
        return {row["url"]: row for row in rows(db, "SELECT * FROM merge_requests")}


def ticks(rig, count=2):  # noqa: F811
    for _ in range(count):
        rig.tick()


def step(card, text="Built it", ended="2026-12-01T10:00:00+00:00", **fields):
    about = {"card": card, "title": f"Old {card}", "url": f"http://b/{card}", "attempt": "a"}
    about |= {"workflow": "workflow::change", "task": "implement", "round": 1, "result": "done"}
    about |= {"started": ended, "ended": ended, "thread": f"t{card}", "link": "http://t3/x"}
    return about | {"text": text} | fields


def many(state, count, title="Card number {}", days=200, body="What was asked. " * 60):
    """This many finished cards, each with steps, comments and a merge request."""
    start = datetime.now(UTC).replace(microsecond=0)
    comments = [{"id": 1, "url": "http://b/1#1", "text": "A comment. " * 20}]
    with database(state) as db:
        for n in range(1, count + 1):
            at = (start - timedelta(days=days) * (count - n) / count).isoformat()
            how = ("live", "live", "live", "closed", "done")[n % 5]
            url = f"https://github.invalid/example/app/pull/{n}"
            copy = {"card": str(n), "title": title.format(n), "url": f"http://b/{n}", "body": body}
            copy |= {"labels": "[]", "comments": json.dumps(comments), "how": how, "ended": at}
            copy |= {"workflow": ("workflow::build", "workflow::small")[n % 2], "request": url}
            copy |= {"filled": 0, "copied": at, "again": None, "tries": 0, "problem": ""}
            put(db, "finished_cards", "card", copy | {"changed": 1})
            about = {"url": url, "iid": str(n), "title": title.format(n), "card": str(n)}
            about |= {"state": "merged", "opened": at, "ended": at, "live": 1, "wanted": 0}
            put(db, "merge_requests", "url", about | {"changed": 1})
        for n in range(1, count + 1):
            for task in ("implement", "review"):
                record = step(str(n), f"What {task} did. " * 100, task=task, thread=f"{task}{n}")
                db.execute(INSERT_STEP + REPLACE_STEP, row(identify(record), record))


# How a card ends.


def test_one_that_goes_live_is_kept_and_stays_readable(lives):  # noqa: F811
    rig = lives  # noqa: F811
    rig.board.rows["1"] = replace(
        rig.board.rows["1"], url="http://b/1", labels=frozenset({"Ready", "urgent"})
    )
    build(rig)
    merge(rig)
    says(rig, done("1", "issue-1"))
    rig.tick()
    assert rig.board.closed == ["1"] and not rig.ended
    copy = kept(rig)
    assert (copy["how"], copy["title"], copy["body"]) == ("live", "Title", "Requirements")
    assert json.loads(copy["labels"]) == ["urgent"] and copy["request"] == URL
    assert copy["comments"] is None  # Asked for beside the polls.
    assert fill(rig) and "Looks right" in kept(rig)["comments"]
    asked = kept(rig)
    fresh = replace_scheduler(rig)
    ticks(fresh, 3)
    assert kept(fresh) == asked  # Its absence from the board isn't a second end.

    def broken(*_):
        raise TrackerError("offline")

    for name in ("cards", "comments", "merge_request", "card"):
        setattr(fresh.board, name, broken)
    server = BoardServer(fresh, 30)
    server.step()
    client = TestClient(create_app(server), base_url="http://127.0.0.1")
    page = client.get("/cards/1")
    assert page.status_code == 200
    text = page.text.partition("<main>")[2]
    order = ["Live</b>", "Merge request on GitLab", "Looks right.", "Requirements", "Built."]
    places = [text.index(part) for part in [*order, "user comment"]]
    assert places == sorted(places)
    assert "<form" not in text and "http://b/1#note_" in text and 'href="http://b/1"' in text
    assert 'href="/cards/1"' in client.get("/done").text


def test_one_closed_by_a_person_is_kept_from_the_second_poll_on(rig):  # noqa: F811
    rig.board.rows["2"] = Card("2", "An idea", "Maybe", "http://b/2", frozenset(), None)
    ticks(rig)
    idea = rig.board.rows.pop("2")
    rig.tick()
    assert kept(rig, "2") is None
    rig.board.rows["2"] = idea  # Paging had skipped it.
    ticks(rig, 3)
    assert kept(rig, "2") is None
    rig.board.rows.pop("2")
    rig.tick()
    rig = replace_scheduler(rig)  # Also across a restart. # noqa: F811
    rig.tick()
    copy = kept(rig, "2")
    assert (copy["how"], copy["title"], copy["body"]) == ("closed", "An idea", "Maybe")


def test_one_at_work_that_a_person_closes_has_its_steps(rig):  # noqa: F811
    rig.tick()
    rig.board.rows.pop("1")
    ticks(rig)
    assert not rig.runs and kept(rig)["how"] == "closed"
    assert [s["result"] for s in History(rig.path).read(["1"])] == ["withdrawn"]


@pytest.mark.parametrize(("column", "how"), [("done", "moved"), (None, "away")])
def test_one_that_a_person_takes_away_is_kept(rig, column, how):  # noqa: F811
    rig.board.rows["2"] = replace(rig.board.rows["1"], id="2", state=None)
    rig.tick()
    rig.board.rows["1"] = replace(rig.board.rows["1"], state=column)
    rig.board.rows["2"] = replace(rig.board.rows["2"], state="ready")
    rig.tick()
    rig.board.rows["2"] = replace(rig.board.rows["2"], state=None)
    ticks(rig)
    assert kept(rig)["how"] == how
    found = cards(rig, {"1": column or ""})
    assert found["count"] >= 1 and HOW[how] in str(found)


def test_one_without_steps_taken_off_the_board_isnt_kept(rig):  # noqa: F811
    """Put back among the ideas, it never was more than that."""
    rig.board.rows["2"] = replace(rig.board.rows["1"], id="2", state="blocked")
    rig.tick()
    rig.board.rows["2"] = replace(rig.board.rows["2"], state=None)
    ticks(rig, 3)
    assert kept(rig, "2") is None


def lost_track(rig, **last):  # noqa: F811
    """As if no poll since the card began had got as far as keeping how it looks."""
    with database(rig.path) as db:
        db.execute("DELETE FROM open_cards")
    rig.runs.clear()
    rig.history.add(step("1", **last))


@pytest.mark.parametrize("noted", [True, False])
def test_one_that_ended_while_the_polls_failed_is_kept_from_its_steps(rig, monkeypatch, noted):  # noqa: F811
    rig.tick()
    lost_track(rig)
    rig.board.rows.clear()
    if noted:
        rig.ended["1"] = {"how": "live", "at": "2026-12-01T10:00:00+00:00", "request": URL}
    rig.save()
    rig = replace_scheduler(rig)  # noqa: F811
    ticks(rig)
    copy = kept(rig)
    assert (copy["how"], copy["title"]) == ("live" if noted else "closed", "Old 1")
    assert not rig.ended
    now = Card("1", "Renamed", "The rest", "http://b/1", frozenset({"x"}), None)
    monkeypatch.setattr(rig.board, "card", lambda card_id: now, raising=False)
    fill(rig)
    copy = kept(rig)
    assert (copy["title"], copy["body"], copy["labels"]) == ("Renamed", "The rest", '["x"]')
    ticks(rig, 3)
    assert kept(rig) == copy


@pytest.mark.parametrize("result, how", [("done", "done"), ("withdrawn", "moved")])
def test_one_in_done_since_the_polls_failed_is_kept(rig, result, how):  # noqa: F811
    rig.tick()
    lost_track(rig, result=result)
    rig.board.rows["1"] = replace(rig.board.rows["1"], state="done")
    ticks(rig)
    assert (kept(rig)["how"], kept(rig)["body"]) == (how, "Requirements")
    assert kept(rig)["ended"] == "2026-12-01T10:00:00+00:00"


def test_one_whose_agent_cant_be_stopped_yet_is_kept_once_it_has(rig, monkeypatch):  # noqa: F811
    rig.tick()
    rig.board.rows["1"] = replace(rig.board.rows["1"], state="done")
    show = rig.t3.show_thread

    def broken(*_, **__):
        raise T3Error("offline")

    monkeypatch.setattr(rig.t3, "show_thread", broken)
    for _ in range(2):
        with pytest.raises(T3Error):
            rig.tick()
    assert kept(rig) is None
    monkeypatch.setattr(rig.t3, "show_thread", show)
    rig.tick()
    assert kept(rig)["how"] == "moved"


def test_one_without_changes_is_done_without_a_merge_request(rig):  # noqa: F811
    build(rig, commit=False, push=False, request=False)
    assert rig.board.rows["1"].state == "done"
    copy = kept(rig)
    assert (copy["how"], copy["request"]) == ("done", None)
    ticks(rig)
    page = Pages(rig).get()
    assert "Nothing was changed" not in page and "no merge request for it" in page
    assert "Looks right." in page and "<form" not in page
    rig.board.rows.pop("1")  # Closed later, by a person: that's no second end.
    ticks(rig, 3)
    assert kept(rig) == copy


def test_opened_again_and_finished_twice_the_newest_copy_counts(lives):  # noqa: F811
    rig = lives  # noqa: F811
    build(rig)
    merge(rig)
    rig.tick()
    fill(rig)
    first = kept(rig)
    ticks(rig)
    # Open again: it isn't finished now, and its page is the one of an open card.
    rig.board.rows["1"] = Card("1", "Title, again", "More", "url", frozenset(), "ready")
    rig.board.requests.clear()
    git(rig.main, "worktree", "add", "-q", str(rig.main.parent / "wt-1"), "issue-1")
    rig.board.notes["1"].append("Once more, please")
    rig.tick()
    pages = Pages(rig)
    assert "Title, again" in pages.get() and "Live</b>" not in pages.get()
    assert "Title" not in pages.http.get("/done/list").text
    assert kept(rig) == first
    reply(rig, "Not asking.\nT3RIG DONE")
    reply(rig, "Built twice.\nT3RIG DONE")
    reply(rig, "Right again.\nT3RIG DONE")
    second = kept(rig)
    assert (second["title"], second["how"], second["comments"]) == ("Title, again", "done", None)
    fill(rig)
    assert "Once more, please" in kept(rig)["comments"]
    page = Pages(rig).get()
    assert all(text in page for text in ("Built.", "Built twice.", "Right again.", "More"))
    assert len(rows_of(rig)) == 1


def rows_of(rig):  # noqa: F811
    return [row for group in cards(rig, {})["groups"] for row in group["rows"]]


# Saving never holds up a card.


def test_comments_that_cant_be_fetched_are_tried_again_later(lives, monkeypatch):  # noqa: F811
    rig = lives  # noqa: F811
    rig.moment = datetime.now(UTC)
    rig.clock = lambda: rig.moment
    build(rig)
    merge(rig)
    comments, asked = rig.board.comments, []

    def broken(card_id):
        asked.append(card_id)
        raise TrackerError("offline <b>")

    monkeypatch.setattr(rig.board, "comments", broken)
    rig.tick()
    assert rig.board.closed == ["1"] and not asked  # Closed, and live, without asking.
    for _ in range(3):
        fill(rig)
    assert len(asked) == 1
    page = Pages(rig).http.get("/cards/1").text
    assert "tries again: offline &lt;b&gt;" in page and "Requirements" in page
    done_page = Pages(rig).http.get("/done").text
    assert "couldn’t get all of 1 card," in done_page
    rig.moment += timedelta(minutes=2)
    fill(rig)
    rig.moment += timedelta(minutes=1)
    fill(rig)
    assert len(asked) == 2  # The second wait is longer.
    monkeypatch.setattr(rig.board, "comments", comments)
    rig.moment += timedelta(hours=1)
    fill(rig)
    assert "Looks right" in kept(rig)["comments"] and kept(rig)["problem"] == ""
    assert not fill(rig)  # Nothing is asked once it's complete.


def test_a_database_that_fails_holds_nothing_up(lives, monkeypatch):  # noqa: F811
    rig = lives  # noqa: F811
    build(rig)
    merge(rig)
    said = []
    rig.out = said.append
    with monkeypatch.context() as patch:

        def broken(*_):
            raise OSError("disk full")

        patch.setattr("t3rig.store.finished.database", broken)
        ticks(rig, 3)
    assert rig.board.closed == ["1"] and kept(rig) is None
    assert sum("disk full" in line for line in said) == 1
    rig = replace_scheduler(rig)  # noqa: F811
    rig.tick()
    assert kept(rig)["how"] == "live" and kept(rig)["request"] == URL


# Merge requests.


def test_every_merge_request_seen_is_kept_also_one_closed_without_merging(rig):  # noqa: F811
    ticks(rig)
    server = BoardServer(rig, 30)
    says(rig, request("1", "issue-1"), request("2", "tidy"), request("3", None, title="Fork"))
    server.look_up()
    found = kept_requests(rig)
    assert [row["card"] for row in found.values()] == ["1", None, None]
    closed = replace(request("1", "issue-1"), state="closed", closed="2026-12-05T10:00:00Z")
    says(rig, closed, done("2", "tidy", 6), request("3", None, title="Fork"))
    server.look_up()
    page = server.page("merges", found=server.ended_requests())
    above, _, below = page.partition('id="finished"')
    assert "Fork" in above and "Request 1" not in above and "Request 2" not in above
    assert below.index("Request 2") < below.index("Request 1") and "Fork" not in below
    assert "Closed without merging" in below and 'href="/cards/1"' in below
    rig.board.rows.pop("1")
    ticks(rig, 3)
    text = Pages(rig).get()
    assert "Merge request on GitLab" in text and "closed without merging 5 December 2026" in text
    assert 'href="/merge-requests?card=1#finished"' in text
    only = server.ended_requests(card="1")
    assert only["count"] == 1


def serve_pages(rig, *requests, size=2):  # noqa: F811
    """The code host's list of all there ever were, and which pages were asked for."""
    asked = []

    def page(number):
        asked.append(number)
        return list(requests[(number - 1) * size : number * size])

    rig.board.every_merge_request = page
    return asked


def test_those_from_before_are_read_once_and_a_few_pages_at_a_time(rig):  # noqa: F811
    ticks(rig)
    asked = serve_pages(rig, *(done(str(n), f"issue-{n}", n % 28 + 1) for n in range(9, 0, -1)))
    fill(rig)
    assert asked == [1, 2] and len(kept_requests(rig)) == 4
    rig = replace_scheduler(rig)  # noqa: F811
    for _ in range(5):
        fill(rig)
    assert asked == [1, 2, 3, 4, 5, 6] and len(kept_requests(rig)) == 9


def test_one_that_ended_unseen_is_looked_for(rig):  # noqa: F811
    ticks(rig)
    asked = serve_pages(rig)
    fill(rig)
    del asked[:]
    server = BoardServer(rig, 30)
    says(rig, request("1", "issue-1"), request("2", "gone"))
    server.look_up()
    says(rig)  # t3rig wasn't running for a while, and neither is among the last ones.
    server.look_up()
    asked = serve_pages(rig, done("3", "x"), done("1", "issue-1"), done("0", "y"))
    for _ in range(3):
        fill(rig)
    assert asked == [1, 2, 3]
    found = {row["iid"]: row["state"] for row in kept_requests(rig).values()}
    assert found["1"] == "merged" and found["2"] == "unknown"
    assert "find out how it ended" in server.page("merges", found=server.ended_requests())


def test_older_merge_requests_that_cant_be_read_wait_longer_each_time(rig):  # noqa: F811
    rig.moment = datetime.now(UTC)
    rig.clock = lambda: rig.moment
    ticks(rig)
    asked = []

    def broken(page):
        asked.append(page)
        raise TrackerError("offline")

    rig.board.every_merge_request = broken
    for _ in range(3):
        fill(rig)
    assert asked == [1]
    assert "offline" in BoardServer(rig, 30).fragment("filling_requests")
    rig.moment += timedelta(minutes=2)
    fill(rig)
    assert asked == [1, 1]


def opened(n, card=None):
    """The merge request opened as the n-th, and merged a day later."""
    when = datetime(2026, 11, 1, 10, tzinfo=UTC) + timedelta(days=n)
    late = (when + timedelta(days=1)).isoformat()
    return replace(done(str(n), card or f"x{n}"), opened=when.isoformat(), merged=late)


def test_all_that_ended_while_t3rig_was_away_are_kept(rig):  # noqa: F811
    rig.moment = datetime(2026, 11, 6, tzinfo=UTC)
    rig.clock = lambda: rig.moment
    first = [opened(n) for n in range(4, 0, -1)]
    serve_pages(rig, *first)
    server = BoardServer(rig, 30)
    says(rig, *first)
    server.look_up()
    for _ in range(3):
        server.fill()
    asked = serve_pages(rig, *first)
    server.look_up()
    assert not server.fill() and asked == []  # Listed as often as it's polled: nothing to read.

    rig.moment += timedelta(days=24)
    ended = [opened(n) for n in range(29, 4, -1)]
    asked = serve_pages(rig, *ended, *first, *(opened(n) for n in range(-50, -60, -1)))
    says(rig, *ended[:10])
    server.look_up()
    for _ in range(9):
        server.fill()
    assert len(kept_requests(rig)) == 29
    assert asked == list(range(1, 14))  # Not those from long before again.


@pytest.mark.parametrize("restarted", [False, True])
def test_without_pages_one_that_came_and_went_is_kept(rig, restarted, monkeypatch):  # noqa: F811
    rig.moment = datetime(2026, 11, 6, tzinfo=UTC)
    rig.clock = lambda: rig.moment
    ticks(rig)
    says(rig)
    serve_pages(rig, opened(1))
    waits = iter([False] * 5 + [True])
    monkeypatch.setattr(rig.stopping, "wait", lambda _: next(waits))
    keep_filling(rig, 30)
    assert len(kept_requests(rig)) == 1

    went = replace(opened(9, "issue-1"), state="closed", merged=None, closed="2026-11-11T10:00:00Z")
    serve_pages(rig, went, opened(1))
    if restarted:
        moment, rig = rig.moment, replace_scheduler(rig)  # noqa: F811
        rig.moment, rig.clock = moment, lambda: rig.moment
        monkeypatch.setattr(rig.stopping, "wait", lambda _: next(waits))
    waits = iter([False] * 5 + [True])

    def later(_):
        rig.moment += timedelta(minutes=30)
        return next(waits)

    monkeypatch.setattr(rig.stopping, "wait", later)
    says(rig)
    keep_filling(rig, 30)
    assert {row["card"] for row in kept_requests(rig).values()} == {None, "1"}


def test_filling_in_goes_on_while_the_polls_fail(lives, monkeypatch):  # noqa: F811
    rig = lives  # noqa: F811
    build(rig)
    merge(rig)
    says(rig, done("1", "issue-1"))
    rig.tick()

    def broken():
        raise T3Error("T3 is away")

    monkeypatch.setattr(rig, "tick", broken)
    server = BoardServer(rig, 30)
    server.step()
    assert "T3 is away" in server.error
    server.fill()
    assert "Looks right" in kept(rig)["comments"]


# What's from before.

BEFORE = (  # The tables as version 0.1.0 had them before finished cards were kept.
    """CREATE TABLE steps (id INTEGER PRIMARY KEY, identity TEXT UNIQUE, card TEXT, title TEXT,
    url TEXT, attempt TEXT, workflow TEXT, task TEXT, round INTEGER, started TEXT, ended TEXT,
    result TEXT, text TEXT, thread TEXT, link TEXT)""",
    "CREATE INDEX steps_by_card ON steps (card)",
    "CREATE INDEX steps_by_end ON steps (julianday(ended))",
    "CREATE TABLE papers (day TEXT PRIMARY KEY, paper TEXT NOT NULL)",
    "CREATE TABLE pairing (id INTEGER PRIMARY KEY, hash TEXT, ends REAL, wrong INTEGER)",
    """CREATE TABLE devices
    (id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT, name TEXT, paired REAL, used REAL)""",
)
FIELDS = "card title url attempt workflow task round started ended result text thread link".split()


def as_before(path):
    """All that the version before reads and writes, with its own statements."""
    with sqlite3.connect(path) as db:
        tables = "SELECT name, sql FROM sqlite_master WHERE name IN ('steps', 'papers', 'devices')"
        found = [db.execute(tables).fetchall()]
        found.append(db.execute(f"SELECT id, identity, {', '.join(FIELDS)} FROM steps").fetchall())
        found.append(db.execute("SELECT day, paper FROM papers").fetchall())
        return found


def test_the_version_before_still_works_with_an_older_database(rig):  # noqa: F811
    path = rig.path.with_suffix(".db")
    with sqlite3.connect(path) as db:
        for statement in BEFORE:
            db.execute(statement)
        for n, record in enumerate([step("10"), step("11", result="withdrawn")]):
            values = [f"i{n}", *(record[name] for name in FIELDS)]
            marks = ", ?" * len(FIELDS)
            query = f"INSERT INTO steps (identity, {', '.join(FIELDS)}) VALUES (?{marks})"
            db.execute(query, values)
        db.execute("INSERT INTO papers VALUES ('2026-12-01', '{\"to\": \"x\"}')")
    db.close()
    before = as_before(path)
    rig.board.rows.clear()
    ticks(rig)
    assert as_before(path) == before
    with sqlite3.connect(path) as db:  # The version before goes on with the file.
        for statement in BEFORE:
            db.execute(re.sub("^CREATE (TABLE|INDEX)", r"CREATE \1 IF NOT EXISTS", statement))
        db.execute(
            "INSERT INTO steps (identity, card, title, url, ended, result) "
            "VALUES ('new', '20', 'Meanwhile', 'u', '2026-12-20T10:00:00+00:00', 'done')"
        )
    db.close()
    rig = replace_scheduler(rig)  # noqa: F811
    ticks(rig)
    assert rig.history.read(["20"])[0]["title"] == "Meanwhile"  # And the newer one reads it.


def test_a_card_the_tracker_doesnt_have_any_more_isnt_asked_for_again(rig, monkeypatch):  # noqa: F811
    def missing(card_id):
        raise Missing("404")

    add(rig, "12", said="Built it", comments=None, again="")
    monkeypatch.setattr(rig.board, "comments", missing)
    assert fill(rig) and not fill(rig) and kept(rig, "12")["problem"] == GONE
    page = Pages(rig).get("/cards/12")
    assert "They can’t be had" in page and "Built it" in page


def test_a_copy_from_before_says_so(rig):  # noqa: F811
    add(rig, "13", filled=1, how="unknown")
    assert "before t3rig kept copies" in Pages(rig).get("/cards/13")


def test_an_edition_and_the_steps_are_read_as_before(rig):  # noqa: F811
    History(rig.path).add(step("5"))
    save_edition(rig.path, "2026-12-01", {"to": "x"})
    ticks(rig, 3)
    assert History(rig.path).read(["5"]) == [step("5")]
    assert read_edition(rig.path, "2026-12-01") == {"to": "x"}


# The pages.


@pytest.fixture
def pages(rig):  # noqa: F811
    rig.board.rows.clear()
    return Pages(rig)


def add(rig, card, title="A title", body="", said="", **fields):  # noqa: F811
    History(rig.path).add(step(card, said, thread=f"x{card}"))
    copy = {"card": card, "title": title, "url": f"http://b/{card}", "body": body, "labels": "[]"}
    copy |= {"comments": "[]", "workflow": "workflow::build", "how": "live", "request": None}
    copy |= {"ended": "2026-12-01T10:00:00+00:00", "filled": 0, "copied": None, "again": None}
    copy |= {"tries": 0, "problem": "", "changed": 1}
    with database(rig.path) as db:
        put(db, "finished_cards", "card", copy | fields)


def test_search_finds_a_word_wherever_it_is_and_says_where(pages):
    add(pages.rig, "1", title="The Purple door")
    add(pages.rig, "2", body=f"Paint it\n{ORIGINAL}\n\nin purple, " + "and so on " * 50)
    add(pages.rig, "3", said="I used PURPLE paint")
    add(pages.rig, "4", title="Blue", body="Not that")
    html = pages.http.get("/done/list", params={"q": "purple"}).text
    assert "3 of 4 finished cards" in html and "<mark>Purple</mark>" in html
    assert re.search(r"In the description: Paint it in <mark>purple</mark>, and so on .*…", html)
    assert re.search(r"In what implement said: I used <mark>PURPLE</mark> paint", html)
    assert "Blue" not in html and "t3rig: original" not in html
    assert not search(pages.rig.path, "original request")
    for q, found in (("purple door", ["1"]), ("paint PURPLE", ["3", "2"]), ("#4", ["4"])):
        assert [card["card"] for card in search(pages.rig.path, q)] == found
    nothing = pages.http.get("/done/list", params={"q": "<i>none"}).text
    assert "No finished card has “&lt;i&gt;none”" in nothing and 'href="/done"' in nothing


def test_nothing_in_a_finished_card_acts_on_the_pages(pages):
    add(pages.rig, "1", title="<script>word</script>", body=HOSTILE, said=HOSTILE)
    add(pages.rig, "2", body=f"word {HOSTILE}", said=f"{HOSTILE} word", workflow='x::"><b>')
    comments = [{"id": 1, "url": "http://b/1#1", "text": HOSTILE * 9}]
    with database(pages.rig.path) as db:
        db.execute("UPDATE finished_cards SET comments = ?", [json.dumps(comments)])
    for path in ("/done", "/done?q=word", "/done?q=script", "/done?q=picture", "/cards/1"):
        html = pages.http.get(path).text
        assert "<script>alert" not in html and "<script>word" not in html, path
        assert "<img" not in html and "<b>" not in html.replace("<b class", "").replace(
            "<b>Live</b>", ""
        ), path
    page = pages.http.get("/cards/1").text
    said = re.findall(r'<div class="said">(.*?)</div>', page, re.S)
    assert len(said) == 3
    for text in said:
        assert {tag for tag, _ in Seen(text).tags} <= TAGS


def after(html):
    """The last row, as "Show more" names it."""
    link = unescape(re.search(r'hx-get="([^"]+after=[^"]+)"', html)[1])
    return parse_qs(urlsplit(link).query)["after"][0]


@pytest.mark.parametrize("path", ["/done", "/merge-requests"])
def test_the_next_part_repeats_nothing_when_more_has_finished_meanwhile(pages, path):
    many(pages.rig.path, 120)
    # All at the same moment: then only their numbers tell them apart.
    with database(pages.rig.path) as db:
        db.execute("UPDATE finished_cards SET ended = '2026-12-01T10:00:00+00:00' WHERE ended > ''")
        db.execute("UPDATE merge_requests SET ended = '2026-12-01T10:00:00+00:00', opened = NULL")
    seen, html = [], pages.http.get(path).text
    rest = html.partition('id="finished"')[2] or html
    for n in (301, 302, 303):
        seen += re.findall(r"Card number (\d+)", rest)
        many(pages.rig.path, 1, title=f"Card number {n}")  # Card 1, now with the newest end.
        if 'class="more-rows"' in rest:
            rest = pages.http.get(f"{path}/list", params={"after": after(rest)}).text
    assert len(seen) == len(set(seen)) == 119
    assert pages.http.get(f"{path}/list?after=odd").status_code == 422


def test_filters_parts_and_the_address(pages):
    many(pages.rig.path, 120)
    first = pages.http.get("/done").text
    assert first.count('class="title"') == PART and "Show 50 more" in first
    assert first.count("Today") == 1 and "120 finished cards" in first
    part = pages.http.get("/done/list", params={"after": after(first), "how": ""})
    assert part.headers["HX-Replace-Url"] == "/done?shown=100"
    assert part.headers["Cache-Control"] == "no-store"
    assert part.text.count('class="title"') == PART and "Show 20 more" in part.text
    # The same rows, days and link, whether they came in parts or at once.
    whole = pages.http.get("/done?shown=100").text
    ids = re.compile(r'id="(card-\d+)"|class="day">([^<]+)')
    assert ids.findall(whole) == ids.findall(first) + ids.findall(part.text)
    some = pages.http.get("/done/list", params={"workflow": "workflow::build", "how": "closed"})
    assert some.headers["HX-Replace-Url"] == "/done?workflow=workflow%3A%3Abuild&how=closed"
    assert "12 of 120 finished cards" in some.text
    again = pages.http.get(some.headers["HX-Replace-Url"]).text
    assert "12 of 120" in again and '<option value="closed" selected>' in again
    assert "fits this filter" in pages.http.get("/done?how=away").text
    assert pages.http.get("/done?shown=0").status_code == 422
    ended = pages.http.get("/merge-requests?shown=100").text
    ended = pages.http.get("/merge-requests/list", params={"after": after(ended)}).text
    assert ended.count('class="title"') == 20 and "more-rows" not in ended


def test_nothing_finished_yet_has_a_sentence(pages):
    assert "No card has finished yet" in pages.http.get("/done").text
    assert "None has been merged or closed yet" in pages.http.get("/merge-requests").text


def test_an_excerpt_is_plain_text_around_the_word():
    text = (
        "## Why\n\n- It's **far** too `slow`.\n\n| a | b |\n| --- | --- |\n| c | d |\n" + "x " * 200
    )
    pieces = excerpt(text, re.compile("slow"))
    assert pieces[:2] == [("Why: It's far too ", False), ("slow", True)]
    assert pieces[2][0].startswith(". a b c d x x") and pieces[2][0].endswith("x…")
    assert ("**", True) in excerpt(text, re.compile(re.escape("**")))
    assert excerpt("slow" + "x" * 500, re.compile("slow")) == [("slow", True), ("…", False)]


def test_a_long_text_is_folded(pages):
    assert folded("Short\n\n- one")["excerpt"] == ""
    text = f"## Why\n\n{'It is `long` and **wide**. ' * 100}"
    assert folded(text)["excerpt"].startswith("Why: It is long and wide")
    add(pages.rig, "1", body=text, said="Short")
    page = pages.get()
    assert page.count('<details class="long">') == 1 and "<code>long</code>" in page


def test_a_thousand_finished_cards_answer_within_a_second(pages):
    many(pages.rig.path, 1000)
    for path in ("/done", "/done?shown=1000", "/done/list?q=what+review", "/done/list?q=nowhere"):
        took = []
        for _ in range(3):  # The best counts: a busy computer can hold up any one of them.
            began = time.monotonic()
            assert pages.http.get(path).status_code == 200
            took.append(time.monotonic() - began)
        assert min(took) < 1, path


def test_the_paper_leads_to_a_finished_cards_page(desk):  # noqa: F811
    finished(desk, "9", 2)
    write(desk, words())
    server = BoardServer(desk, 60)
    client = TestClient(create_app(server), base_url="http://127.0.0.1")
    path = f"/paper/{TODAY}/1"
    assert 'href="http://b/9"' in client.get(path).text  # Not kept yet.
    add(desk, "9")
    assert 'href="/cards/9"' in client.get(path).text
    assert client.get("/cards/9").status_code == 200


def test_an_open_page_of_a_card_that_has_ended_leads_on(rig):  # noqa: F811
    pages = Pages(rig)
    ticks(rig)
    rig.board.rows.pop("1")
    ticks(rig)
    pages.look()
    assert "See what came of it" in pages.server.fragment("card", "1")


# An open list follows. It's loaded again whenever its mark changes.


def looks(pages):
    """What a page that loads the list now gets, and the mark it then has."""
    mark = re.search(r'data-mark="([^"]*)"', pages.server.fragment("filling_cards"))[1]
    return mark, pages.server.done()["count"]


def test_a_list_loaded_in_the_middle_of_a_poll_is_loaded_again(rig, monkeypatch):  # noqa: F811
    board = rig.board
    board.rows["1"] = replace(board.rows["1"], state=None)
    pages, during = Pages(rig), []
    pages.server.step()
    board.rows["1"] = replace(board.rows["1"], state="done")
    listen = rig.listen
    # Its copy is there, and the pages still have the board from before, with the open card.
    monkeypatch.setattr(rig, "listen", lambda: (listen(), during.append(looks(pages))))
    pages.server.step()
    ((mark, count),), (newer, all_of_them) = during, looks(pages)
    assert (count, all_of_them) == (0, 1) and newer != mark


def test_a_card_that_finishes_while_the_page_is_made_is_on_it_or_loaded(rig, monkeypatch):  # noqa: F811
    pages = Pages(rig)
    look, late = pages.server.done, []

    def finishes(**asked):
        found = look(**asked)
        if not late:
            late.append(add(rig, "9", "A late one"))
        return found

    monkeypatch.setattr(pages.server, "done", finishes)
    page = pages.http.get("/done").text
    mark, _ = looks(pages)
    assert "A late one" in page or f'data-mark="{mark}"' not in page
