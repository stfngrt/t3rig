import json
import subprocess
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from t3rig.boards import Card
from t3rig.page import BoardServer, create_app
from t3rig.paper import editions, gather, publish, read_edition
from t3rig.project import load_project
from t3rig.scheduler import Scheduler
from t3rig.threads import MemoryT3, TaskError

NOW = datetime.now().astimezone()
TODAY = NOW.date().isoformat()
STORY = {"kicker": "k", "headline": "It <b>works</b>", "standfirst": "s", "body": "one\n\ntwo"}


class ReadOnlyBoard:
    """Any write is an AttributeError."""

    def __init__(self, *cards):
        self.rows = cards

    def cards(self):
        return list(self.rows)


@pytest.fixture
def desk(tmp_path):
    project = replace(load_project(Path("tasks.yaml")), cwd=tmp_path)
    board = ReadOnlyBoard(
        Card("1", "Ready one", "", "http://b/1", frozenset(), "ready"),
        Card("2", "Stuck one", "", "http://b/2", frozenset(), "blocked"),
    )
    return Scheduler(project, board, MemoryT3(), tmp_path / "state.json")


def finished(desk, card, hours_ago, text="did it"):
    desk.history.add(
        {"card": card, "title": f"Card {card}", "url": f"http://b/{card}", "attempt": "a"}
        | {"workflow": "w", "task": "implement", "round": 1, "started": None, "result": "done"}
        | {"ended": (NOW - timedelta(hours=hours_ago)).isoformat(), "text": text}
        | {"thread": f"{card}-{hours_ago}", "link": None}
    )


def write(desk, reply):
    desk.t3.messages.clear()  # MemoryT3 reuses the id of a thread with the same title.

    def answer(_seconds):
        thread = desk.t3.sent[-1][0]
        desk.t3.say(thread, reply)
        desk.t3.put("", threadId=thread, status="completed")

    return publish(desk.project, desk.board, desk.t3, desk.path, NOW, sleep=answer)


def words(**changes):
    page = {"lead": STORY | {"about": "#9"}, "stories": [], "briefs": [], "risk": None} | changes
    return f"```json\n{json.dumps(page)}\n```\nT3RIG DONE"


def test_the_facts_cover_a_day_and_change_nothing(desk):
    finished(desk, "9", 2, "inside")
    finished(desk, "9", 30, "too old")
    facts = gather(desk, NOW)
    told = {card["id"]: card for card in facts["cards"]}
    assert [step["said"] for step in told["#9"]["steps_today"]] == ["inside"]
    assert told["#9"]["column"] == "closed" and told["#1"]["column"] == "Ready"
    assert [card["title"] for card in facts["needs"]] == ["Stuck one"]
    assert not desk.t3.launched


def test_commits_are_facts_too(desk):
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@b", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q"], cwd=desk.project.cwd, check=True)
    commit = [*git, "commit", "-q", "--allow-empty", "-m", "A fix\n\nWhy | how"]
    subprocess.run(commit, cwd=desk.project.cwd, check=True)
    change = gather(desk, NOW + timedelta(minutes=1))["changes"][0]
    assert change["title"] == "A fix" and change["about"] == "Why | how"
    assert change["url"] == f"https://gitlab.com/stfngrt/t3rig/-/commit/{change['id']}"


def test_a_paper_is_written_and_shown(desk):
    finished(desk, "9", 2)
    path = write(desk, words(briefs=[{"about": "#1", "text": "Queued up"}]))
    assert path.name == f"{TODAY}.json" and len(desk.t3.archived) == 1
    with TestClient(create_app(BoardServer(desk, 60)), base_url="http://localhost") as client:
        page = client.get("/paper").text
        assert client.get(f"/paper/{TODAY}").text == page
        assert client.get("/paper/2020-01-01").status_code == 404
        assert client.get("/paper/..%2Fstate").status_code == 404
    assert "It &lt;b&gt;works" in page and 'href="http://b/9"' in page and "Queued up" in page
    assert "Stuck one" in page


@pytest.mark.parametrize(
    "reply",
    [
        "I'd rather not\nT3RIG DONE",
        words().removesuffix("T3RIG DONE"),
        words(lead=STORY | {"about": "#404"}),
        words(lead=STORY | {"about": "#9", "headline": ""}),
        words(stories=["x"]),
    ],
)
def test_a_bad_page_keeps_the_earlier_one(desk, reply):
    finished(desk, "9", 2)
    before = write(desk, words()).read_text()
    with pytest.raises(TaskError):
        write(desk, reply)
    assert read_edition(desk.path, TODAY) == json.loads(before)
    assert len(desk.t3.archived) == 2


def test_a_quiet_day_needs_no_agent(desk):
    publish(desk.project, desk.board, desk.t3, desk.path, NOW)
    assert editions(desk.path) == [TODAY] and not desk.t3.launched
    assert "A quiet day" in BoardServer(desk, 60).paper(None)


def test_no_paper_yet(desk):
    assert "No paper yet" in BoardServer(desk, 60).paper(None)
