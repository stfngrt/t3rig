"""t3rig with a tracker that has no website, no program, no code and no numbers as ids: the one in
memory_tracker.py. The code is on the stand-in for GitHub from test_services.py."""

import json
import re
from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from t3rig.cli import main
from t3rig.config.project import load_project
from t3rig.pages.app import create_app
from t3rig.pages.merges import look_up, view
from t3rig.pages.page import BoardServer
from t3rig.pages.paper import gather, publish, read_edition, save_edition, tree
from t3rig.pages.snapshot import snapshot
from t3rig.services import TRACKERS, repo_address
from t3rig.services.boards import TrackerError
from t3rig.t3.threads import TaskError
from t3rig.work.pause import pause, resume
from t3rig.work.scheduler import Scheduler, code_host, state_file
from tests.helpers.memory_tracker import Memory
from tests.pages.test_paper import NOW, answering, story, words
from tests.services.test_code_host import FOREIGN, FRIEND, STRANGER, prompts
from tests.services.test_services import Code
from tests.work.test_merge_requests import TASKS, git, reply, rig, to_lead, worktree  # noqa: F401

ALONE = TASKS.replace("kind: gitlab", "kind: memory").replace("repo: example/app", "repo: APP")
ALONE = ALONE.replace("steps: [ready-check, implement, review]", "steps: [implement, review]")
CODE = "code: {kind: github, repo: owner/code}\n"
OFF = ALONE.replace("merge_requests: true\n", "").replace(", approve: Approve", "")


@pytest.fixture
def memory(monkeypatch):
    memory = Memory()
    memory.register(monkeypatch)
    return memory


def start(rig, text):  # noqa: F811
    """The rig from test_merge_requests with these settings, as after a restart."""
    path = rig.main / "tasks.yaml"
    path.write_text(text)
    project = load_project(path)
    board = TRACKERS[project.tracker.kind].connect(project.tracker)
    new = Scheduler(project, board, rig.t3, rig.path, code=code_host(project, board))
    new.main = rig.main
    return new


def test_a_cards_whole_way(rig, memory, monkeypatch):  # noqa: F811
    card = memory.add(12, "ready")
    code = Code("github", card)
    code.register(monkeypatch)
    rig = start(rig, CODE + ALONE)
    rig.tick()
    folder = worktree(rig, card)
    assert "push the branch issue-APP-12" in prompts(rig)[0]
    assert "https://tracker.invalid/APP-12" in prompts(rig)[0]

    def push(name):
        (folder / name).write_text("new\n")
        git(folder, "add", ".")
        git(folder, "commit", "-qm", name)
        git(folder, "push", "-q", "origin", "issue-APP-12")
        return git(folder, "rev-parse", "HEAD")

    code.request = code.opened(push("feature"))
    reply(rig, "Built.\nT3RIG DONE", card)
    reply(rig, "Fine.\nT3RIG DONE", card)
    assert memory.rows[card].state == "approve"

    code.say("Rename it", FRIEND, "conversation")
    code.say(FOREIGN, STRANGER, "conversation")
    memory.say(card, "And on the card")
    memory.say(card, FOREIGN, STRANGER)
    rig.board.move(memory.rows[card], "ready")
    rig = start(rig, CODE + ALONE)
    rig.tick()
    assert memory.rows[card].state == "running"
    assert "Rename it" in prompts(rig)[-1] and "And on the card" in prompts(rig)[-1]
    assert not any(FOREIGN in text for text in prompts(rig) + to_lead(rig))
    code.request["head"]["sha"] = push("fix")
    reply(rig, "Fixed.\nT3RIG DONE", card)
    reply(rig, "Fine.\nT3RIG DONE", card)
    assert memory.rows[card].state == "approve"

    memory.say(card, "Merging now")
    rig.tick()
    told = f"t3rig: the operator commented on card APP-12. https://tracker.invalid/{card}#"
    assert to_lead(rig)[-1].startswith(told)

    code.merged()
    rig.tick()
    assert memory.rows[card].state == "done" and not memory.is_open(card) and not rig.runs
    assert to_lead(rig)[-1].startswith("t3rig: card APP-12 is now in Done.")
    for each in (rig, start(rig, CODE + ALONE)):
        each.tick()
        (row,) = view(each, snapshot(each), look_up(each))["merge_requests"]["merged"]
        assert row["ref"] == "APP-12"


def test_a_branch_that_only_looks_like_a_cards_names_none(rig, memory, monkeypatch):  # noqa: F811
    code = Code("github", "tracker-cleanup")
    code.register(monkeypatch)
    code.request = code.opened("a" * 40)
    rig = start(rig, CODE + ALONE)
    (row,) = view(rig, snapshot(rig), look_up(rig))["merge_requests"]["open"]
    assert row["ref"] == ""


def test_the_page_moves_it_out_of_every_column(rig, memory):  # noqa: F811
    card = memory.add(12, "ready")
    rig = start(rig, OFF)
    client = TestClient(create_app(BoardServer(rig, 60)), base_url="http://127.0.0.1")
    path, body = f"/api/cards/{card}/move", {"from": "ready", "to": ""}
    assert client.post(path, json=body, headers={"X-T3rig": "1"}).status_code == 200
    assert memory.rows[card].state is None


# A tracker that hosts no code.


def test_merge_requests_need_code(tmp_path, memory):
    path = tmp_path / "tasks.yaml"
    path.write_text(ALONE)
    with pytest.raises(TaskError, match="merge_requests needs `code`, because Memory hosts no"):
        load_project(path)
    path.write_text(CODE + ALONE)
    assert repo_address(load_project(path).code_host) == "github.com/owner/code"
    path.write_text(OFF)
    project = load_project(path)
    assert project.code_host is None and not project.apart


def test_code_cant_be_on_a_service_that_is_only_a_tracker(tmp_path, memory):
    path = tmp_path / "tasks.yaml"
    path.write_text("code: {kind: memory, repo: APP}\n" + ALONE)
    said = "unknown code memory, choose from ['github', 'gitlab']"
    with pytest.raises(TaskError, match=re.escape(said)):
        load_project(path)


def test_without_code_a_card_is_done_after_its_last_step(rig, memory):  # noqa: F811
    card = memory.add(12, "ready")
    rig = start(rig, OFF)
    assert rig.code is rig.board  # It has no method of a code host, so asking for one would fail.
    worktree(rig, card)
    reply(rig, "Built.\nT3RIG DONE", card)
    memory.say(card, "Looks good")
    reply(rig, "Fine.\nT3RIG DONE", card)
    assert memory.rows[card].state == "done"
    assert any("commented on card APP-12" in text for text in to_lead(rig))


# The paper.


def finished(rig, card):  # noqa: F811
    rig.history.add(
        {"card": card, "title": "Card 12", "url": f"https://tracker.invalid/{card}"}
        | {"attempt": "a", "workflow": "w", "task": "implement", "round": 1, "started": None}
        | {"result": "done", "ended": (NOW - timedelta(hours=1)).isoformat(), "text": "did it"}
        | {"thread": "t", "link": "http://t3/step"}
    )


def written(rig, memory):  # noqa: F811
    """Today's paper on card APP-12 and a commit, and the commit's id."""
    finished(rig, memory.add(12, "ready"))
    end = datetime.now().astimezone() + timedelta(minutes=1)
    facts = gather(rig, end)
    sha = next(change["id"] for change in facts["changes"])
    about = {"about": [sha]}
    page = words(
        story("On the card", about=["APP-12"]),
        story("On the commit", **about),
        briefs=[about | {"text": "In brief"}],
        risk=about | {"text": "In danger"},
    )
    rig.t3.put("paper", threadId="paper")
    publish(rig.project, rig.t3, rig.path, facts, sleep=answering(rig.t3, page))
    return facts["to"][:10], sha


@pytest.fixture
def paper(rig, memory):  # noqa: F811
    """The paper of a tracker without code."""
    text = OFF.replace("tasks:\n", "tasks:\n  paper: {provider: codex, instructions: Write.}\n")
    rig = start(rig, "worktrees: false\n" + text)
    rig.day, rig.sha = written(rig, memory)
    rig.client = TestClient(create_app(BoardServer(rig, 60)), base_url="http://127.0.0.1")
    return rig


def row_of(page, headline):
    """A story's line in the side list."""
    side = page.partition('<aside class="side"')[2].partition("</aside>")[0]
    return next(row for row in side.split("<li>") if f"<span>{headline}</span>" in row)


def test_the_side_list_names_a_storys_card_or_change(paper):
    page = paper.client.get("/").text
    commits_icon, cards_icon = 'd="M3 12h5.500', 'd="M5 4.500h14'
    card, change = row_of(page, "On the card"), row_of(page, "On the commit")
    assert "<small>APP-12</small>" in card and cards_icon in card and commits_icon not in card
    assert "<small>change</small>" in change and commits_icon in change
    older = read_edition(paper.path, paper.day)  # A paper written before this has its records too.
    older["records"][paper.sha]["url"] = "https://github.com/owner/code/commit/abc"
    older["words"]["stories"][0]["about"] = ["#5"]
    older["records"]["#5"] = older["records"].pop("APP-12") | {"id": "#5"}
    save_edition(paper.path, paper.day, older)
    (entry,) = tree(paper.path, None, datetime.fromisoformat(paper.day).date())["newest"]
    assert [item["source"] for item in entry["topics"]["k"]] == ["#5", "change"]


def test_commits_without_a_known_code_host_have_no_links(paper):
    front = paper.client.get("/").text.partition("<main")[2]
    record = paper.client.get(f"/paper/{paper.day}/2").text.partition("<main")[2]
    assert re.search(r"At risk</span> In danger</p>", front)
    assert "<li>In brief</li>" in front
    assert "<h3>start</h3>" in record and f"Change {paper.sha}" in record
    for page in (front, record):
        assert 'href=""' not in page and "commit/" not in page and "None" not in page
    assert '<a href="/cards/APP-12">' in paper.client.get(f"/paper/{paper.day}/1").text
    assert '"url"' not in json.dumps(read_edition(paper.path, paper.day)["records"][paper.sha])


# `t3rig check`.


@pytest.mark.parametrize(
    ("text", "here", "said"),
    [
        (TASKS, {"gh"}, ["GitLab needs `glab`, which isn't installed. Then sign in with "]),
        (TASKS, {"glab"}, []),
        (CODE + TASKS, {"glab", "gh"}, []),
        (CODE + TASKS, set(), ["GitLab needs `glab`", "GitHub needs `gh`"]),
        (
            TASKS.replace("repo: example/app", "repo: example/app\n  host: git.example"),
            set(),
            ["Then sign in with `glab auth login --hostname git.example`"],
        ),
        (
            "code: {kind: gitlab, repo: a/b, host: git.example}\n" + TASKS,
            set(),
            ["with `glab auth login` and `glab auth login --hostname git.example`"],
        ),
        ("code: {kind: gitlab, repo: a/b}\n" + TASKS, set(), ["with `glab auth login`\n"]),
        (OFF, set(), []),
    ],
)
def test_check_warns_of_a_missing_program(
    tmp_path, capsys, monkeypatch, memory, installed, text, here, said
):
    def fails(*_, **__):
        raise AssertionError("check contacted something")

    monkeypatch.setattr("t3rig.services.forge.run_json", fails)
    installed.intersection_update(here)
    path = tmp_path / "tasks.yaml"
    path.write_text(text)
    assert main(["check", str(path)]) == 0
    lines = [x for x in capsys.readouterr().err.splitlines(True) if "origin" not in x]
    assert len(lines) == len(said)
    assert all(x.startswith("warning: ") and part in x for x, part in zip(lines, said, strict=True))


# Existing settings.


@pytest.mark.parametrize(
    ("tracker", "said"),
    [
        ("{kind: jira, repo: a/b}", "unknown tracker jira, choose from ['github', 'gitlab']"),
        ("{kind: gitlab}", "tracker.repo must be a non-empty string"),
        ("{kind: gitlab, repo: app}", "expected tracker.repo like owner/repo"),
        ("{kind: gitlab, repo: a/../b}", "expected tracker.repo like owner/repo"),
        ("{kind: github, repo: a/b/c}", "expected tracker.repo like owner/repo"),
        ("{kind: gitlab, repo: a/b, project_id: P}", "project_id selects a GitHub Project"),
        ("{kind: github, repo: a/b, project_id: ''}", "project_id must be a non-empty string"),
        ("{kind: github, repo: a/b, host: ''}", "tracker.host must be a non-empty string"),
    ],
)
def test_a_wrong_tracker_is_refused_as_before(tmp_path, tracker, said):
    path = tmp_path / "tasks.yaml"
    path.write_text(f"tracker: {tracker}\n" + "tasks" + TASKS.partition("\ntasks")[2])
    with pytest.raises(TaskError) as error:
        load_project(path)
    assert str(error.value) == said


@pytest.mark.parametrize(
    ("tracker", "key"),
    [
        ("{kind: gitlab, repo: a/b/c}", "536308aa82ffb127ee2d"),
        ("{kind: github, repo: a/b}", "0b6d19c25a9f3961890a"),
        ("{kind: gitlab, repo: a/b, host: gitlab.com}", "6d95db9fc026593c930e"),
        ("{kind: gitlab, repo: a/b, host: git.example}", "9fbcd6b7644240818fd4"),
        ("{kind: github, repo: a/b, host: git.example}", "b03785ee8f396c8f790f"),
        ("{kind: github, repo: a/b, project_id: PVT_1}", "d5366357b6e751d64f40"),
    ],
)
def test_the_state_files_name_never_changes(tmp_path, tracker, key):
    """With another name, a running t3rig would forget its cards after an update."""
    path = tmp_path / "tasks.yaml"
    path.write_text(f"tracker: {tracker}\n" + "tasks" + OFF.partition("\ntasks")[2])
    assert state_file(load_project(path)).name == f"tasks-{key}.json"


def test_one_object_serves_a_gitlab_repository_with_board_and_code(tmp_path):
    path = tmp_path / "tasks.yaml"
    same = "code: {kind: gitlab, repo: Example/App, host: gitlab.com}\n"
    for code, shared in [("", True), (same, True), (CODE, False)]:
        path.write_text(code + TASKS)
        project = load_project(path)
        board = TRACKERS["gitlab"].connect(project.tracker)
        assert (code_host(project, board) is board) == shared
    path.write_text(TASKS.replace("kind: gitlab", "kind: github"))
    project = load_project(path)
    board = TRACKERS["github"].connect(project.tracker)
    assert code_host(project, board) is not board


@pytest.mark.parametrize("handed_in", [True, False])
def test_a_card_on_its_way_to_a_merge_request_when_code_is_taken_away(
    rig,  # noqa: F811
    memory,
    monkeypatch,
    handed_in,
):
    card = memory.add(12, "ready")
    code = Code("github", card)
    code.register(monkeypatch)
    rig = start(rig, CODE + ALONE)
    rig.tick()
    code.request = code.opened(git(worktree(rig, card), "rev-parse", "HEAD"))
    reply(rig, "Built.\nT3RIG DONE", card)
    if not handed_in:
        fails = Mock(side_effect=TrackerError("offline"))  # Just as the last step has passed.
        monkeypatch.setattr(rig.code, "merge_request", fails)
        with pytest.raises(TrackerError):
            reply(rig, "Fine.\nT3RIG DONE", card)
        start(rig, OFF).tick()
        assert memory.rows[card].state == "done"  # It had no changes.
        return
    reply(rig, "Fine.\nT3RIG DONE", card)
    rig.board.move(memory.rows[card], "ready")
    pause(rig.path, "a test")
    rig = start(rig, OFF)
    rig.tick()
    assert memory.rows[card].state == "ready" and card in rig.runs
    resume(rig.path)
    rig.tick()
    assert memory.rows[card].state == "running"
