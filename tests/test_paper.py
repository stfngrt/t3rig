import json
import subprocess
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from t3rig.boards import Card
from t3rig.page import BoardServer, create_app
from t3rig.paper import BRANCH, editions, gather, publish, read_edition, save_edition, tree
from t3rig.project import load_project
from t3rig.scheduler import Scheduler
from t3rig.t3 import T3Error
from t3rig.threads import MAX_MESSAGE, MemoryT3, TaskError, length

NOW = datetime.now().astimezone().replace(hour=12)
TODAY = NOW.date().isoformat()
CHANGE = {"X-T3rig": "1"}


class ReadOnlyBoard:
    """Any write is an AttributeError."""

    def __init__(self, *cards):
        self.rows = cards

    def cards(self):
        return list(self.rows)


@pytest.fixture
def desk(tmp_path):
    project = replace(load_project(Path("tasks.yaml")), cwd=tmp_path, worktrees=False)
    board = ReadOnlyBoard(
        Card("1", "Ready one", "", "http://b/1", frozenset(), "ready"),
        Card("2", "Stuck one", "", "http://b/2", frozenset(), "blocked"),
        Card("3", "An idea", "", "http://b/3", frozenset(), None),
    )
    return Scheduler(project, board, MemoryT3(), tmp_path / "state.json")


def finished(desk, card, hours_ago, text="did it"):
    desk.history.add(
        {"card": card, "title": f"Card {card}", "url": f"http://b/{card}", "attempt": "a"}
        | {"workflow": "w", "task": "implement", "round": 1, "started": None, "result": "done"}
        | {"ended": (NOW - timedelta(hours=hours_ago)).isoformat(), "text": text}
        | {"thread": f"{card}-{hours_ago}", "link": "http://t3/step"}
    )


def answering(t3, reply):
    def answer(_seconds):
        thread = t3.sent[-1][0]
        t3.say(thread, reply)
        t3.put("", threadId=thread, status="completed")

    return answer


def write(desk, reply, end=NOW):
    desk.t3.messages.clear()  # MemoryT3 reuses the id of a thread with the same title.
    facts = gather(desk, end)
    return publish(desk.project, desk.t3, desk.path, facts, sleep=answering(desk.t3, reply))


def story(headline="It <b>works</b>", **changes):
    parts = {"kicker": "k", "headline": headline, "summary": "In short", "body": "one\n\ntwo"}
    return parts | {"about": ["#9"]} | changes


def words(*stories, **changes):
    page = {"stories": stories or [story()], "briefs": [], "risk": None, "next": None} | changes
    return f"```json\n{json.dumps(page)}\n```\nT3RIG DONE"


@pytest.fixture
def client(desk):
    # Without entering it, so the polling doesn't start.
    return TestClient(create_app(BoardServer(desk, 60)), base_url="http://localhost")


def test_the_facts_cover_a_day_and_change_nothing(desk):
    finished(desk, "9", 2, "inside")
    finished(desk, "9", 30, "too old")
    facts = gather(desk, NOW)
    told = {card["id"]: card for card in facts["cards"]}
    assert [step["said"] for step in told["#9"]["steps"]] == ["inside"]
    assert told["#9"]["column"] == "Closed" and told["#1"]["column"] == "Ready"
    assert told["#3"]["column"] == "Not started"
    assert [card["title"] for card in facts["needs"]] == ["Stuck one"]
    assert not desk.t3.launched


def git(folder, *args):
    who = ["-c", "user.name=a", "-c", "user.email=a@b", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *who, *args], cwd=folder, check=True, capture_output=True)


def test_commits_are_facts_too(desk):
    git(desk.project.cwd, "init", "-q")
    git(desk.project.cwd, "commit", "--allow-empty", "-m", "A fix\n\nWhy | how")
    change = gather(desk, datetime.now().astimezone() + timedelta(minutes=1))["changes"][0]
    assert change["title"] == "A fix" and change["about"] == "Why | how"
    assert change["url"] == f"https://github.com/stfngrt/t3rig/commit/{change['id']}"


def test_the_writer_works_in_its_own_worktree(desk, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "--allow-empty", "-m", "x")
    desk.project = replace(desk.project, cwd=repo, worktrees=True)
    desk.t3.project_root = str(repo)
    finished(desk, "9", 2)
    with pytest.raises(TaskError):  # MemoryT3's worktree isn't a real one, but it was asked for.
        write(desk, "no")
    assert desk.t3.launched[0]["workspaceStrategy"]["branch"] == BRANCH


def test_a_paper_leads_down_to_the_work(desk, client):
    finished(desk, "9", 2, "I <i>did</i> it")
    day = write(desk, words(story(), story("Second"), briefs=[{"about": ["#1"], "text": "Queued"}]))
    assert day == TODAY and len(desk.t3.settled) == 1 and not desk.t3.archived
    front = client.get("/").text
    assert "It &lt;b&gt;works" in front and f'href="/paper/{TODAY}/1"' in front
    assert "Queued" in front and "Stuck one" in front and "one\n" not in front
    page = client.get(f"/paper/{TODAY}/1").text
    assert "<p>two</p>" in page and "I &lt;i&gt;did" in page
    assert 'href="http://b/9"' in page and 'href="http://t3/step"' in page
    assert f'href="/paper/{TODAY}/2"' in page


@pytest.mark.parametrize("path", ["2020-01-01", f"{TODAY}/3", f"{TODAY}/-1", "..%2Fstate"])
def test_only_real_papers_are_served(desk, client, path):
    finished(desk, "9", 2)
    write(desk, words())
    assert client.get(f"/paper/{path}").status_code in {404, 422}


def test_the_archive_lists_and_searches_every_paper(desk, client):
    finished(desk, "9", 2)
    write(desk, words(story("Newest")))
    older = json.dumps(read_edition(desk.path, TODAY)).replace("Newest", "Zürich opens")
    save_edition(desk.path, "2025-01-02", json.loads(older))
    page = client.get("/archive").text
    assert "Newest" in page and "Zürich opens" in page and "January 2025" in page
    found = client.get("/archive", params={"q": "zÜrich"}).text.partition("<main>")[2]
    assert "Zürich opens" in found and "Newest" not in found
    assert "No paper does" in client.get("/archive", params={"q": "nothing"}).text
    assert "No. 1<" in client.get("/paper/2025-01-02").text


def test_the_side_list_groups_papers_by_age(desk):
    finished(desk, "9", 2)
    write(desk, words(story("A", kicker="Specs"), story("B"), story("C", kicker="Specs")))
    days = [(NOW - timedelta(days=n)).date().isoformat() for n in (0, 3, 9, 40)]
    for day in days[1:]:
        save_edition(desk.path, day, read_edition(desk.path, TODAY))
    groups = tree(desk.path, None, NOW.date())
    shown = {name: [entry["day"] for entry in entries] for name, entries in groups.items()}
    assert shown == {"newest": [days[0]], "week": [days[1]], "last_week": [days[2]]}
    specs = groups["newest"][0]["topics"]["Specs"]
    assert [(item["headline"], item["place"]) for item in specs] == [("A", 1), ("C", 3)]
    assert days[3] in [entry["day"] for entry in tree(desk.path, days[3], NOW.date())["week"]]


@pytest.mark.parametrize(
    "reply",
    [
        "I'd rather not\nT3RIG DONE",
        words().removesuffix("T3RIG DONE"),
        words(story(about=["#404"])),
        words(story(about="#9")),
        words(story("")),
        words("x"),
        words(stories=[]),
        words(risk={"about": [], "text": "x"}),
    ],
)
def test_a_bad_page_keeps_the_earlier_one(desk, reply):
    finished(desk, "9", 2)
    before = read_edition(desk.path, write(desk, words()))
    with pytest.raises(TaskError):
        write(desk, reply)
    assert read_edition(desk.path, TODAY) == before
    assert len(desk.t3.settled) == 2 and not desk.t3.archived


def test_a_paper_written_again_replaces_the_days(desk):
    finished(desk, "9", 2)
    write(desk, words(story("First")))
    write(desk, words(story("Again")))
    assert editions(desk.path) == [TODAY]
    assert read_edition(desk.path, TODAY)["words"]["stories"][0]["headline"] == "Again"


def test_a_quiet_day_needs_no_agent(desk, client):
    assert "No paper yet" in client.get("/").text
    publish(desk.project, desk.t3, desk.path, gather(desk, NOW))
    assert editions(desk.path) == [TODAY] and not desk.t3.launched
    assert "A quiet day" in client.get("/").text and "A quiet day" in client.get("/archive").text


def test_the_paper_is_written_from_the_page(desk):
    server = BoardServer(desk, 60)
    server.writing = True
    server.write_paper()  # A quiet day, so no agent.
    assert editions(desk.path) and server.written and not server.writing
    desk.board.cards = lambda: 1 / 0
    server.write_paper()
    assert "division" in server.fragment("writing")


def test_options_need_this_machine_and_the_header(desk, client):
    at = {"at": "07:30"}
    assert client.post("/api/paper/schedule", json=at).status_code == 403
    assert client.post("/api/paper").status_code == 403
    assert client.post("/api/paper/schedule", json={"at": "x"}, headers=CHANGE).status_code == 400
    assert client.post("/api/paper/schedule", json=at, headers=CHANGE).json() == at
    assert BoardServer(desk, 60).every == "07:30"
    away = TestClient(create_app(BoardServer(desk, 60), "10.0.0.2"), base_url="http://10.0.0.2")
    assert away.post("/api/paper", headers=CHANGE).status_code == 403
    assert "data-schedule" in client.get("/").text and "data-schedule" not in away.get("/").text


def test_the_paper_is_due_once_a_day(desk):
    server = BoardServer(desk, 60)
    morning = NOW.replace(hour=7, minute=30)
    assert not server.is_due(NOW)
    server.schedule("07:30")
    assert not server.is_due(morning - timedelta(minutes=1)) and server.is_due(morning)
    publish(desk.project, desk.t3, desk.path, gather(desk, morning - timedelta(hours=3)))
    assert server.is_due(morning)  # One written in the night isn't the morning's.
    publish(desk.project, desk.t3, desk.path, gather(desk, morning))
    assert not server.is_due(NOW)
    server.tried = date.today()
    assert not server.is_due(NOW)


def test_a_writer_that_never_got_its_task_is_archived(desk, monkeypatch):
    finished(desk, "9", 2)

    def offline(*_):
        raise T3Error("offline")

    monkeypatch.setattr(desk.t3, "send", offline)
    with pytest.raises(T3Error):
        write(desk, words())
    assert len(desk.t3.archived) == 1 and not desk.t3.settled


def records(desk):
    """What the writer was sent, read back."""
    return json.loads(desk.t3.sent[-1][1].partition("\nRecords:\n")[2])


def test_a_busy_day_fits_one_message(desk, monkeypatch):
    for card in range(100, 140):
        for hours in (9, 6, 3):  # Umlauts and emoji grow in the records.
            finished(desk, str(card), hours, f"{hours} hours ago " + "ü😀 " * 1000)
    landed = [
        {"id": f"c{n}", "url": "u", "landed": NOW.isoformat(), "title": f"Change {n}"}
        | {"about": "why " * 200}
        for n in range(60)
    ]
    monkeypatch.setattr("t3rig.paper.commits", lambda *_: landed)
    day = write(desk, words(story(about=["#100"])))
    text, sent = desk.t3.sent[-1][1], records(desk)
    assert length(text) <= MAX_MESSAGE and "too long for one message" in text
    cards = {card["id"]: card for card in sent["cards"]}
    assert {f"#{n}" for n in range(100, 140)} | {"#1", "#2", "#3"} == cards.keys()
    assert all(card["title"] and card["url"] for card in cards.values())
    assert [change["title"] for change in sent["changes"]] == [f"Change {n}" for n in range(60)]
    # Early steps go first: every card still has its last one.
    assert all(cards[f"#{n}"]["steps"][-1]["said"].startswith("3 hours") for n in range(100, 140))
    saved = read_edition(desk.path, day)
    assert len(saved["records"]["#100"]["steps"]) == 3
    assert len(saved["records"]["#100"]["steps"][0]["said"]) == 1500
    assert saved["figures"][1][0] == 120


def test_the_longest_texts_are_shortened_first(desk):
    finished(desk, "9", 2, "short")
    for card in range(100, 180):
        finished(desk, str(card), 2, "x" * 1500)
    write(desk, words())
    said = {
        card["id"]: card["steps"][0]["said"] for card in records(desk)["cards"] if card["steps"]
    }
    assert said["#9"] == "short" and len(said) == 81
    assert all(said[f"#{n}"].endswith("x [...]") for n in range(100, 180))


def test_an_ordinary_day_is_sent_as_it_is(desk):
    finished(desk, "9", 2, "x" * 1500)
    facts = gather(desk, NOW)
    expected = json.dumps({k: facts[k] for k in ("from", "to", "cards", "changes")}, indent=1)
    write(desk, words())
    text = desk.t3.sent[-1][1]
    assert text.endswith(f"The paper is dated {facts['to']}.\n\nRecords:\n{expected}")


def test_a_day_that_never_fits_keeps_the_earlier_paper(desk):
    finished(desk, "9", 2)
    before = read_edition(desk.path, write(desk, words()))
    (desk.project.cwd / "AGENTS.md").write_text("x" * 110_000)
    for card in range(100, 200):
        finished(desk, str(card), 2)
    with pytest.raises(TaskError, match="104 cards and 0 changes"):
        write(desk, words())
    assert read_edition(desk.path, TODAY) == before
    assert len(desk.t3.launched) == 1
