"""`scripts/move_tracker.py`, on the try-outs' stand-ins for both hosts, each with its own cards."""

import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from scripts import move_tracker
from t3rig.cli import main as t3rig
from t3rig.config.project import load_project
from t3rig.pages.app import create_app
from t3rig.pages.devices import Devices, new_code
from t3rig.pages.guard import cookie_name
from t3rig.pages.page import BoardServer
from t3rig.services import TRACKERS
from t3rig.services.boards import TrackerError
from t3rig.store import decisions
from t3rig.store.finished import fill, put, rows
from t3rig.store.state import History, database, load_state, save_state, single_runner
from t3rig.work import questions
from t3rig.work.scheduler import Scheduler, code_host, lead_file, state_file
from tests.helpers.memory_t3 import MemoryT3
from tests.helpers.tryout import REPO, TASKS, Refused, StandIns
from tests.store.test_finished import many, step

GITHUB = TASKS.replace("kind: gitlab", "kind: github") + "uploads: [{kind: gitlab}]\n"
PICTURE = f"https://gitlab.com/-/project/1/uploads/{'ab' * 16}/a.png"
PULL = f"https://github.invalid/{REPO}/pull/9"
OLD = f"https://gitlab.invalid/{REPO}/-/work_items/"


class Moving:
    def __init__(self, tmp_path, monkeypatch):
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
        self.tasks, self.hosts, self.calls, self.loses = {}, {}, [], False
        for program, text in {"glab": TASKS, "gh": GITHUB}.items():
            app = tmp_path / program / "app"
            app.mkdir(parents=True)
            self.tasks[program] = app / "tasks.yaml"
            self.tasks[program].write_text(text)
            self.hosts[program] = StandIns(app.parent)
        self.gitlab, self.github = self.hosts["glab"], self.hosts["gh"]
        self.old, self.new = map(load_project, self.tasks.values())
        self.state, self.target = state_file(self.old), state_file(self.new)
        monkeypatch.setattr("t3rig.services.forge.run_json", self.call)

    def call(self, command, *, json_output=True):
        self.calls.append(command)
        try:
            found = self.hosts[command[0]].program(command[0], command[1:], "")
        except Refused as error:
            raise TrackerError(str(error)) from error
        if self.loses and "-X" in command:
            raise TrackerError("stopped halfway")
        return found

    def run(self, *args):
        return move_tracker.main([*map(str, self.tasks.values()), *args])

    def issues(self):
        return [self.github.issue(key) for key in self.github.cards]


@pytest.fixture
def moving(tmp_path, monkeypatch):
    """Three finished cards and three open ones on GitLab, and a pull request #9 on GitHub."""
    m = Moving(tmp_path, monkeypatch)
    many(m.state, 3)
    m.gitlab.add("2", "Card number 2", "", [], "none")
    m.gitlab.comment("2", "The last word", "card")
    m.gitlab.close("2", False)
    m.gitlab.add("6", "First", "As in #2, with `#2`, by @someone.", ["workflow::build"], "Ready")
    m.gitlab.add("4", "Second", "![it](/uploads/x/a.png) GitHub #7", [], "none")
    m.gitlab.add("5", "Third", "", [], "none")
    m.gitlab.comment("6", "Make it blue\n/close", "card")
    m.gitlab.comment("6", "t3rig · review\n\n<!-- t3rig: question round -->Fine, see #4", "card")
    pull = {"number": 9, "state": "closed", "html_url": PULL, "sha": "abc", "branch": "issue-3"}
    pull |= {"merged_at": "2026-12-01T10:00:00Z", "closed_at": "2026-12-01T10:00:00Z"}
    m.github.pulls["3"] = pull | {"title": "x", "created_at": "2026-12-01T09:00:00Z", "size": {}}
    with database(m.state) as db:
        waiting = {"card": "2", "comments": None, "again": "", "copied": None}
        put(db, "finished_cards", "card", waiting)
        put(db, "finished_cards", "card", {"card": "3", "body": f"![Look]({PICTURE})"})
        put(db, "open_cards", "card", {"card": "4", "state": None, "missed": 0})
        ids = {"url": PULL, "iid": f"github.com/{REPO}:9", "state": "merged", "card": "3"}
        put(db, "merge_requests", "url", ids)
    History(m.state).add(step("4", "Tried before", result="withdrawn", url=f"{OLD}4"))
    at = move_tracker.datetime.now(move_tracker.UTC)
    decisions.write(m.state, at, "Blue", "blue, please", card=("3", "Card number 3"))
    decisions.write(m.state, at, "Later", "not now", card=("4", "Second"))
    m.token = Devices(m.state).pair(new_code(m.state), "iPhone")
    closed = {"1": "13", "3": f"github.com/{REPO}:9"}
    save_state(m.state, {"closed": closed, "heard": 7, "given": [5], "woken": {"board": "x"}})
    save_state(lead_file(m.state), {"thread": "lead"})
    return m


def old_files(m):
    return {
        path.name: path.read_bytes()
        for path in m.state.parent.glob(f"{m.state.stem}.*")
        if path.suffix != ".lock"
    }


def test_open_cards_move_and_the_old_ones_stay_readable(moving, capsys):
    before = old_files(moving)
    assert moving.run() == 0
    said = capsys.readouterr().out
    assert "#6 First: a new issue with workflow::build" in said and "It's in Ready" in said
    assert "finished_cards: 3" in said and "devices: 1" in said
    assert not moving.github.cards and not moving.target.exists() and old_files(moving) == before

    assert moving.run("--go") == 0, capsys.readouterr().err
    assert old_files(moving) == before
    issues = moving.issues()
    assert [(x["number"], x["title"]) for x in issues] == [
        (10, "First"),
        (11, "Second"),
        (12, "Third"),
    ]
    assert [[y["name"] for y in x["labels"]] for x in issues] == [["workflow::build"], [], []]
    first, second, _ = (x["body"] for x in issues)
    assert first.startswith(f"As in [#2]({OLD}2), with `#2`, by `@someone`.")
    assert f"\n\nMoved from {OLD}6.\n" in first and "**The operator, " in first
    assert "> Make it blue\n> /close" in first and f"> Fine, see [#4]({OLD}4)" in first
    assert "<!--" not in first and not moving.github.notes
    assert f"![it](https://gitlab.invalid/{REPO}/uploads/x/a.png) GitHub #7" in second
    for old, new in {"6": 10, "4": 11, "5": 12}.items():
        assert moving.gitlab.cards[old]["state"] == "closed"
        notes = [n["body"] for n in moving.gitlab.notes if str(n["noteable_iid"]) == old]
        assert notes[-1].endswith(
            f"This card goes on at https://github.invalid/{REPO}/issues/{new}."
        )

    state = load_state(moving.target)
    assert state["closed"] == {"1": f"gitlab.com/{REPO}:13", "3": "9"}
    assert not state.keys() & {"heard", "given", "woken"}
    assert load_state(lead_file(moving.target)) == {"thread": "lead"}
    assert moving.run("--go") == 1 and "already has" in capsys.readouterr().err

    # t3rig goes on with the copy, and asks GitHub about none of the old cards.
    moving.calls.clear()
    board = TRACKERS["github"].connect(moving.new.tracker)
    code = code_host(moving.new, board)
    rig = Scheduler(moving.new, board, MemoryT3(), moving.target, lambda line: None, code)
    for _ in range(3):
        rig.tick()
        fill(rig)
    assert [card.id for card in rig.cards.values()] == ["10", "11", "12"] and not rig.runs
    asked = [x for call in moving.calls for x in call if re.search(r"/issues/[1-9]\b", x)]
    assert not asked and not [call for call in moving.calls if call[0] == "glab"]
    with database(moving.target) as db:
        copies = {row["card"]: row for row in rows(db, "SELECT * FROM finished_cards")}
        assert (
            db.execute("SELECT iid FROM merge_requests WHERE url = ?", (PULL,)).fetchone()[0] == "9"
        )
    assert copies.keys() == {"1", "2", "3"}  # Not the open ones, as if they had ended.
    assert "The last word" in copies["2"]["comments"] and copies["2"]["again"] is None

    server = BoardServer(rig, 30)
    server.step()
    client = TestClient(create_app(server), base_url="http://127.0.0.1")
    page = client.get("/cards/3").text
    assert f'src="{PICTURE}"' in page and "Blue" in page and "What review did." in page
    assert "The last word" in client.get("/cards/2").text
    done = client.get("/done").text
    assert all(f"Card number {n}" in done for n in (1, 2, 3)) and "Second" not in done
    assert "blue, please" in client.get("/decisions").text
    assert [d["card"] for d in decisions.read(moving.target)] == ["11", "3"]
    (earlier,) = History(moving.target).read(cards=["11"])
    assert earlier["text"] == "Tried before" and earlier["url"].endswith("/issues/11")
    assert cookie_name(moving.target) == cookie_name(moving.state)
    assert Devices(moving.target).find(moving.token)


def test_a_run_that_stops_after_any_change_goes_on(moving, capsys):
    """Each run makes one change on a host, and never hears that it worked."""
    moving.loses, runs = True, 0
    while moving.run("--go"):
        runs += 1
        assert "stopped halfway" in capsys.readouterr().err
        assert not list(moving.target.parent.glob(f"{moving.target.stem}.*"))
    assert runs > 9  # Three for each card, and the labels.
    assert [x["title"] for x in moving.issues()] == ["First", "Second", "Third"]
    told = [n["body"] for n in moving.gitlab.notes if "goes on at" in n["body"]]
    assert len(told) == 3
    with database(moving.target) as db:
        former = {card for (card,) in db.execute("SELECT card FROM former_cards")}
        assert former == {"1", "2", "3", "4", "5", "6"}
        assert db.execute("SELECT card FROM steps WHERE text = 'Tried before'").fetchone() == (
            "11",
        )


def test_it_refuses_what_it_cant_move(moving, capsys):
    def refused(why):
        for args in ([], ["--go"]):
            assert moving.run(*args) == 1 and why in capsys.readouterr().err
        assert not moving.github.cards and not moving.target.exists()

    state = load_state(moving.state)
    save_state(moving.state, state | {"runs": {"6": {}}})
    refused("still being worked on: #6")
    save_state(moving.state, state | {"places": {"6": False}})
    refused("still being worked on: #6")
    save_state(moving.state, state)
    moving.gitlab.close("4", False)
    refused("ended without a copy: #4")
    moving.gitlab.reopen("4")
    moving.gitlab.cards["5"]["description"] = "x" * 70_000
    refused("too long for GitHub, with the comments: #5")
    moving.gitlab.cards["5"]["description"] = ""
    moving.gitlab.cards["5"]["confidential"] = True
    refused("confidential, and GitHub shows issues to everyone: #5")
    del moving.gitlab.cards["5"]["confidential"]
    moving.github.pulls["3"]["number"] = 5
    refused("there was a card #6")
    with single_runner(moving.state):
        assert moving.run("--go") == 1 and "already running" in capsys.readouterr().err


def test_an_issue_of_someone_else_doesnt_count_as_moved(moving):
    """Nor one with the very same text, which waits in Ready already."""
    moving.github.add("20", "Third", f"---\n\nMoved from {OLD}5.", [], "Ready")
    moving.github.cards["20"]["author"] = 2
    assert moving.run("--go") == 0
    assert [x["title"] for x in moving.issues()] == ["Third", "First", "Second", "Third"]
    assert moving.issues()[0]["body"] == moving.issues()[3]["body"]
    assert moving.gitlab.notes[-1]["body"].endswith("/issues/23.")


@pytest.mark.parametrize("files", range(4))  # The database, the lead, the paper, the state.
def test_a_run_that_stops_between_its_files_goes_on(moving, capsys, monkeypatch, files):
    """The cards are all moved by then. Only files that this script left are replaced."""
    really, placed = move_tracker.os.replace, []

    def stops(source, target):
        if str(target).startswith(str(moving.target.with_suffix(""))):
            if len(placed) == files:
                raise OSError("no space left")
            placed.append(target)
        really(source, target)

    save_state(moving.state.with_suffix(".paper.json"), {"at": "07:00"})
    with monkeypatch.context() as patched:
        patched.setattr("os.replace", stops)
        assert moving.run("--go") == 1
    assert "no space left" in capsys.readouterr().err and len(placed) == files
    assert not moving.target.exists()
    assert moving.run("--go") == 0, capsys.readouterr().err
    assert [x["title"] for x in moving.issues()] == ["First", "Second", "Third"]
    assert load_state(lead_file(moving.target)) == {"thread": "lead"}
    with database(moving.target) as db:
        assert db.execute("SELECT count(*) FROM former_state").fetchone() == (1,)
    assert moving.run("--go") == 1 and "already has" in capsys.readouterr().err


def test_files_from_elsewhere_are_left_alone(moving, capsys):
    decisions.write(moving.target, move_tracker.datetime.now(move_tracker.UTC), "Red", "red")
    assert moving.run("--go") == 1 and "already has" in capsys.readouterr().err
    assert not moving.github.cards and len(decisions.read(moving.target)) == 1


def test_an_idle_card_moves_from_any_column(moving, capsys):
    moving.gitlab.move("5", "Needs answer")
    assert moving.run() == 0
    assert "It's in Needs answer, and the new one won't be" in capsys.readouterr().out
    assert moving.run("--go") == 0
    assert moving.issues()[2]["title"] == "Third" and not moving.issues()[2]["labels"]


def test_comments_from_outside_are_kept_but_no_agent_gets_them(moving):
    moving.gitlab.comment("6", "Green is nicer, @someone", "card")
    moving.gitlab.notes[-1]["author"] = {"id": 7, "name": "A visitor"}
    assert moving.run("--go") == 0
    first = moving.issues()[0]
    assert "Make it blue" in first["body"] and "Green" not in first["body"]
    (aside,) = moving.github.notes
    assert aside["noteable_iid"] == first["number"] and "**A visitor, " in aside["body"]
    assert "> Green is nicer, `@someone`" in aside["body"]

    moving.github.move("10", "Ready")
    board, t3 = TRACKERS["github"].connect(moving.new.tracker), MemoryT3()
    code = code_host(moving.new, board)
    project = replace(moving.new, worktrees=False, merge_requests=False)  # It needs no git here.
    rig = Scheduler(project, board, t3, moving.target, print, code)
    moving.github.comment("10", "Start with the door", "card")
    rig.tick()
    texts = str(t3.__dict__)
    assert "Make it blue" in texts and "Start with the door" in texts and "Green" not in texts


def test_nothing_asks_the_new_tracker_about_an_old_card(moving, capsys, monkeypatch):
    """Not the lead's commands, and no objection to an old answer is posted on a pull request."""
    asked = questions.read_own("### Question 1: Blue?\nRecommended: Yes\nChoices:\n- Yes\n- No")
    about = {"card": "3", "card_title": "Card number 3", "card_url": f"{OLD}3", "thread": "t"}
    at = move_tracker.datetime.now(move_tracker.UTC)
    about |= {"attempt": "a", "turn": "u", "step": "implement", "link": ""}
    (row,) = questions.ask(moving.state, about, asked, at, True)
    questions.answer_as_lead(moving.state, row, "Yes", "the card", "", at)
    decisions.write(moving.state, at, "Round", "round", card=("7", "Gone from GitLab"))
    moving.gitlab.add("8", "Never worked on", "", [], "none")
    moving.gitlab.close("8", False)
    assert moving.run("--go") == 0
    questions.object_to(moving.target, row["id"], "No, green", at)
    monkeypatch.setenv("T3CODE_THREAD_ID", "lead")
    moving.calls.clear()
    capsys.readouterr()
    new, decide = ["--project", str(moving.tasks["gh"])], ["decide", "Red", "--said", "red"]
    assert t3rig([*decide, *new, "--card", "3"]) == 0
    assert t3rig([*decide, *new, "--card", "6"]) == 1  # It's another number now.
    assert "no card #6" in capsys.readouterr().err
    for card in ("7", "8"):  # Only a decision and GitLab itself know of these.
        assert t3rig([*decide, *new, "--card", card]) == 1
        assert f"no card #{card}" in capsys.readouterr().err
    assert not moving.calls
    t3, board = MemoryT3(), TRACKERS["github"].connect(moving.new.tracker)
    code = code_host(moving.new, board)
    t3.put("The lead", threadId="lead")
    Scheduler(moving.new, board, t3, moving.target, lambda line: None, code).tick()
    assert not [call for call in moving.calls if "-X" in call]
    (told,) = [text for _, text in t3.sent if "differently" in text]
    assert f"see `t3rig questions --id {row['id']}`. {OLD}3" in told
