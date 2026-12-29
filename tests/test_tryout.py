"""The try-outs' stand-ins, in `tryout.py`: one card from Ready to live, through the real `t3rig`
command and real git, so that they can't fall behind the code unnoticed."""

import io
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import tryout

REPOSITORY = Path(__file__).parents[1]


@pytest.fixture
def go(tmp_path, monkeypatch, capsys):
    """Runs a command as a tester would, with `typed` as its input. Returns what it printed."""
    monkeypatch.setenv("T3RIG_TRYOUTS", str(tmp_path))
    names = set()

    def go(command, name, *args, fails=False, typed=""):
        names.add(name)
        monkeypatch.setattr("sys.stdin", io.StringIO(typed))
        code = tryout.main([command, name, *args])
        said = capsys.readouterr()
        assert (code != 0) == fails, said.out + said.err
        return said.out + said.err

    yield go
    for name in names:
        if (tmp_path / name).exists():
            tryout.main(["stop", name])


def press(page, button):
    """Pause or resume from the page: a t3rig command would take a second to start. Resuming polls
    at once, so it also saves waiting for the next poll."""
    request = urllib.request.Request(f"{page}api/{button}", b"", {"X-T3rig": "1"})
    with urllib.request.urlopen(request, timeout=10):
        pass


def read(address):
    with urllib.request.urlopen(address, timeout=10) as reply:
        return reply.read().decode()


def states(page):
    """What the page says of each open pull request."""
    with urllib.request.urlopen(f"{page}api/board", timeout=10) as reply:
        found = json.load(reply)["merge_requests"]["open"]
    return {row["title"]: row["label"] for row in found}


def test_a_card_goes_from_ready_to_live(go, tmp_path):
    go("start", "one")
    assert "already" in go("start", "one", fails=True)
    go("start", "two")  # Side by side: nothing below may show up there.
    go("add", "two", "1", "--title", "Another card")
    go("add", "one", "1", "--title", "Say hello", "--label", "workflow::build")
    page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]

    go("wait", "one", "1", "implement")
    go("push", "one", "1", "--file", "hello.txt", "--text", "hello")
    go("pull", "one", "tidy", "--title", "Tidy up")
    press(page, "pause")
    go("end", "one", "1", "Built it.")
    assert "at work" not in go("wait", "one", "1", "In review")
    go("comment", "one", "1", "Is it polite?", "--on", "pull")
    press(page, "resume")
    go("wait", "one", "1", "review")
    go("end", "one", "1", "Looks right.")
    press(page, "resume")
    go("wait", "one", "1", "Approve")
    listed = {"Say hello": "Ready for you", "Tidy up": "Ready for you"}
    assert tryout.until(lambda: states(page) == listed, 10), states(page)
    go("comment", "one", "1", "Why?", "--on", "line")
    go("checks", "one", "tidy", "running")
    listed = {"Say hello": "Open comments", "Tidy up": "Tests running"}
    assert tryout.until(lambda: states(page) == listed, 10), states(page)
    assert "open comments" in go("merge", "one", "1", fails=True)
    go("resolve", "one", "1")
    go("merge", "one", "1")
    press(page, "resume")
    go("wait", "one", "1", "closed")

    folder = tmp_path / "one"
    assert (folder / "app" / "hello.txt").read_text() == "hello\n"
    assert (folder / "live.txt").read_text().startswith("1 ")
    shown = go("show", "one", "--full")
    assert "card 1: Say hello [closed, Done, workflow::build]" in shown
    assert "Looks right." in shown and "t3rig: Live." in shown
    assert "t3rig: card #1 is now in Approve" in shown  # To the lead.
    assert "the operator commented on the merge request of card #1" in shown

    # Its pages stay, also after a restart while GitLab and GitHub fail. The paper leads there.
    press(page, "paper")
    busy = tryout.until(lambda: re.findall(r"(T\d+)[^\n]*running", go("show", "one")), 10)
    story = {"kicker": "k", "headline": "It greets", "summary": "s", "body": "b", "about": ["#1"]}
    edition = {"stories": [story], "briefs": [], "risk": None, "next": None}
    go("end", "one", busy[-1], f"```json\n{json.dumps(edition)}\n```")
    assert tryout.until(lambda: "It greets" in read(page), 10)
    told = re.search(r"paper/[\d-]+/1", read(page))[0]
    for again in (False, True):
        if again:
            go("fail", "one", "glab", "10000")
            go("fail", "one", "gh", "10000")
            go("halt", "one")
            page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]
        for path in ("cards/1", "done", "merge-requests"):
            assert "Say hello" in read(f"{page}{path}"), path
        assert "Looks right." in read(f"{page}cards/1")
        assert 'href="/cards/1"' in read(page + told)

    other = go("show", "two")
    assert "card 1: Another card [Ready]" in other and "T1" not in other

    go("stop", "one")
    assert not folder.exists() and tryout.processes(folder) == []
    assert "Another card" in go("show", "two")
    assert "no try-out" in go("show", "one", fails=True)


def test_the_sign_in_is_renewed_on_the_page_and_in_the_terminal(go, tmp_path):
    go("start", "one")
    page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]
    credential = tmp_path / "one" / "config" / "t3rig" / "credentials.json"

    def needs():
        with urllib.request.urlopen(f"{page}needs", timeout=10) as reply:
            return reply.read().decode()

    def renew():
        body = json.dumps({"key": re.search('data-renew="([^"]+)"', needs())[1]}).encode()
        headers = {"X-T3rig": "1", "Content-Type": "application/json"}
        with urllib.request.urlopen(
            urllib.request.Request(f"{page}api/sign-in/renew", body, headers), timeout=10
        ):
            pass

    assert "T3 sign-in" not in needs()
    go("sign-in", "one", "48", "--access", "full-access")
    assert "T3 sign-in ends" in needs()
    go("fail", "one", "renewal")
    before = credential.read_text()
    with pytest.raises(urllib.error.HTTPError) as refused:
        renew()
    assert "HTTP 400" in refused.value.read().decode() and credential.read_text() == before
    renew()
    assert "T3 sign-in" not in needs()
    assert json.loads(credential.read_text())["access"] == "full-access"
    assert json.loads(before)["access_token"] != json.loads(credential.read_text())["access_token"]

    go("sign-in", "one", "-1")
    assert "T3 sign-in ended" in needs()
    go("add", "one", "1", "--label", "workflow::build")  # Can't start until it's renewed.
    assert "Signed in" in go("t3rig", "one", "login", "--access", "auto")
    assert "T3 sign-in" not in needs()
    go("wait", "one", "1", "implement")


def test_it_cant_reach_the_real_ones(go, tmp_path, monkeypatch):
    real = REPOSITORY / "tasks.yaml"
    assert "example/app" in go("start", "one", "--tasks", str(real), fails=True)
    assert "8765" in go("start", "one", "--port", "8765", fails=True)
    assert "names" in go("start", "../one", fails=True)
    with monkeypatch.context() as patch:
        patch.setenv("XDG_STATE_HOME", str(tmp_path))
        patch.setenv("T3RIG_TRYOUTS", str(tmp_path / "t3rig"))
        assert "real state" in go("start", "one", fails=True)
    assert list(tmp_path.iterdir()) == []  # A refused one leaves nothing behind.

    go("start", "one")
    assert "8765" in go("t3rig", "one", "run", "--port", "8765", fails=True)
    assert "own tasks.yaml" in go("t3rig", "one", "check", str(real), fails=True)
    tasks = tmp_path / "one" / "app" / "tasks.yaml"
    kept = tasks.read_text()
    tasks.write_text(f"cwd: {REPOSITORY}\n{kept}")
    assert "own folder" in go("t3rig", "one", "run", "--once", fails=True)
    shutil.copy(real, tasks)
    assert "example/app" in go("t3rig", "one", "run", "--once", fails=True)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    home = tryout.environment(tmp_path / "one")
    assert not {"DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"} & home.keys()  # To systemd.
    assert all(
        home[key].startswith(str(tmp_path / "one"))
        for key in ("HOME", "PATH", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "T3CODE_HOME")
    )


POLISH = {
    "kind": "role",
    "name": "polish",
    "fields": {"instructions": "Polish it.", "provider": "claude-code", "mode": "auto"},
}


def ask(page, path, **body):
    """What the page's own script would send, and the status and answer."""
    headers = {"X-T3rig": "1", "Content-Type": "application/json"}
    request = urllib.request.Request(f"{page}{path}", json.dumps(body).encode(), headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            return reply.status, reply.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def test_labels_are_listed_created_and_changed(go):
    go("start", "one")
    assert go("labels", "one").strip() == "there are no labels"
    assert "label workflow::change" in go("t3rig", "one", "setup")
    assert "column Ready" not in go("t3rig", "one", "setup")  # It's all there now.
    page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]
    tag = {"tag": "workflow::change", "color": "#112233", "description": "Most changes"}
    assert ask(page, "api/settings/tags", **tag)[0] == 200
    assert "workflow::change #112233 Most changes" in go("labels", "one")
    assert "Most changes" in read(f"{page}settings/tags/list")

    # A role is there all the same when its tag can't be created. The page can do that later.
    go("fail", "one", "labels")
    assert ask(page, "api/settings/create", **POLISH)[0] == 200
    assert "task::polish" not in go("labels", "one")
    assert ask(page, "api/settings/tags/create", tag="task::polish")[0] == 200
    assert "task::polish" in go("labels", "one")


def test_a_card_goes_through_a_workflow_made_on_the_page(go):
    go("start", "one")
    page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]
    assert ask(page, "api/settings/create", **POLISH)[0] == 200
    flow = {"kind": "workflow", "name": "shiny", "fields": {"steps": ["implement", "polish"]}}
    assert ask(page, "api/settings/create", **flow)[0] == 200

    go("add", "one", "1", "--title", "Say hello", "--label", "workflow::shiny")
    go("wait", "one", "1", "implement")
    remove = {"kind": "role", "name": "polish"}
    assert "shiny" in ask(page, "api/settings/remove", **remove)[1]
    flow = {"kind": "workflow", "name": "shiny"}
    code, said = ask(page, "api/settings/remove", **flow)
    assert code == 400 and "#1" in said, said
    # Without the role in it, the workflow is no reason any more, but the card still is.
    steps = {"workflows.shiny.steps": ["implement"]}
    assert ask(page, "api/settings", changes=steps)[0] == 200
    code, said = ask(page, "api/settings/remove", **remove)
    assert code == 400 and "#1" in said and "shiny" not in said, said

    go("push", "one", "1", "--file", "hello.txt", "--text", "hello")
    go("end", "one", "1", "Built it.")
    go("wait", "one", "1", "polish")  # It keeps the steps it started with.
    assert "Polish it." in go("show", "one", "--full")
    go("end", "one", "1", "Polished it.")
    go("wait", "one", "1", "Approve")
    go("merge", "one", "1")
    go("wait", "one", "1", "closed")
    assert tryout.until(lambda: ask(page, "api/settings/remove", **remove)[0] == 200, 10)


def test_a_tasks_yaml_that_git_is_writing_is_read_again(tmp_path, monkeypatch):
    path = tmp_path / "app" / "tasks.yaml"
    path.parent.mkdir()
    path.write_text("")
    monkeypatch.setattr(tryout.time, "sleep", lambda _: path.write_text(tryout.TASKS))
    assert "Ready" in tryout.StandIns(tmp_path).columns()


@pytest.mark.parametrize("program", ["glab", "git"])
def test_a_call_can_hang_or_fail(go, tmp_path, program):
    go("start", "one")
    folder = tmp_path / "one"
    command = {"glab": ["glab", "api", "user"], "git": ["git", "fetch", "-q", "origin"]}[program]
    env = tryout.environment(folder)

    def call():
        return subprocess.run(command, cwd=folder / "app", env=env, timeout=3).returncode

    assert call() == 0
    go("hang", "one", program)
    with pytest.raises(subprocess.TimeoutExpired):
        call()
    assert call() == 0
    go("fail", "one", program)
    assert call() != 0


@pytest.mark.parametrize("what", ["glab", "move"])
def test_t3rig_stops_while_a_poll_waits_for_a_program_that_hangs(go, tmp_path, what):
    """A move that was under way is taken up after the restart, without a second comment."""
    go("start", "one")
    folder = tmp_path / "one"
    go("add", "one", "1", "--title", "Say hello", "--label", "workflow::build")
    page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]
    go("wait", "one", "1", "implement")
    go("push", "one", "1", "--file", "hello.txt", "--text", "hello")
    go("hang", "one", what, "1000")
    go("end", "one", "1", "Built it.")

    def calls():
        found = set()
        for pid in tryout.processes(folder):
            try:
                if b"/bin/glab" in Path(f"/proc/{pid}/cmdline").read_bytes():
                    found.add(pid)
            except OSError:
                continue  # It ended.
        return found

    def hangs():
        before = calls()
        time.sleep(1)
        return before & calls()

    assert tryout.until(hangs, 20)
    pid, began = tryout.runner(folder), time.monotonic()
    for _ in range(2):  # Under `uv run`, a signal can come twice.
        os.kill(pid, signal.SIGTERM)
    assert tryout.until(lambda: pid not in tryout.processes(folder), 12)
    assert time.monotonic() - began < 8
    assert "Traceback" not in (folder / "t3rig.log").read_text()

    go("hang", "one", what, "0")
    assert page in go("t3rig", "one", "run")
    go("wait", "one", "1", "review")
    assert go("show", "one", "--full").count("comment: t3rig · implement") == 1


def test_nothing_waits_for_good(go, tmp_path):
    go("start", "one")
    go("add", "one", "1")
    began = time.monotonic()
    said = go("wait", "one", "1", "Approve", "--limit", "0.3", fails=True)
    assert "card 1 is in Ready" in said and time.monotonic() - began < 5
    assert "at work" in go("end", "one", "1", "Done.", fails=True)

    # A crash of the stand-ins themselves: every command says so, and `stop` still cleans up.
    (pid,) = tryout.processes(tmp_path / "one")
    os.kill(pid, 9)
    assert re.search("aren't running", go("show", "one", fails=True))
    go("stop", "one")
    assert not (tmp_path / "one").exists()


ROUND = """### Question 1: Which colour?
Recommended: Blue
Choices:
- Blue: as the other pages
- Red: it stands out

### Question 2: May anyone see it?
For: operator, it's theirs
Recommended: No"""


def test_the_lead_answers_and_passes_on_with_the_commands(go):
    def typed(text, *args, **more):
        return go("t3rig", "one", *args, typed=text, **more)

    go("start", "one")
    go("add", "one", "1", "--title", "Paint it")
    page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", ROUND, "--line", "")
    go("wait", "one", "1", "Needs answer")
    assert "Which colour?" in go("t3rig", "one", "questions")
    typed("Green, as the logo\n", "answer", "1", "1", "--because", "docs/look.md")
    assert "--said" in go(
        "t3rig", "one", "answer", "1", "2", "--because", "x", "--accept", fails=True
    )
    assert "--choice" in typed("", "pass-on", "1", "2", fails=True)
    typed("It has names.", "pass-on", "1", "2", "--choice", "No: only you", "--choice", "Yes: all")
    assert tryout.until(lambda: "It has names." in read(f"{page}needs"), 10)
    needs = read(f"{page}needs")
    assert "May anyone see it?" in needs and "only you" in needs
    said = ["--because", "in T3, today", "--said", "no, never"]
    go("t3rig", "one", "answer", "1", "2", "--accept", *said)
    go("wait", "one", "1", "In progress")
    sent = go("show", "one", "1", "--full")
    assert "Green, as the logo" in sent and "no, never" in sent


def test_a_card_waits_for_another_without_a_question(go):
    go("start", "one")
    go("add", "one", "2", "--title", "First things", "--column", "none")
    go("add", "one", "1", "--title", "Paint it")
    page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]
    go("wait", "one", "1", "ready-check")
    go("label", "one", "2", "workflow::small")
    go("end", "one", "1", "It comes after that one.", "--line", "T3RIG WAIT #2")
    go("label", "one", "2", "Ready")
    go("wait", "one", "2", "implement")
    # The pages follow a moment after the step has started.
    assert tryout.until(lambda: "Waiting for #2" in read(f"{page}board"), 10)
    assert "Paint it" not in read(f"{page}needs")
    go("push", "one", "2", "--file", "hello.txt", "--text", "hello")
    go("end", "one", "2", "Built it.")
    go("wait", "one", "2", "Approve")
    assert tryout.until(lambda: "First things" in read(f"{page}needs"), 10)
    assert "Paint it" not in read(f"{page}needs")
    go("merge", "one", "2")
    go("wait", "one", "2", "closed")
    go("wait", "one", "1", "ready-check")


# t3rig goes live with a new version of itself.

BEFORE = "2d5d045842e6ac0a8cc7a03f2a862e4b3727c289"  # The last that kept settings beside its state.
OLDER = {"max_parallel": 2} | {f"workflows.{x}.max_review_rounds": 1 for x in ("change", "small")}


@pytest.fixture
def itself(go, tmp_path):
    """A service with the version before, with the settings it keeps, and a card for this one."""
    known = subprocess.run(["git", "cat-file", "-e", BEFORE], cwd=REPOSITORY, capture_output=True)
    if known.returncode:  # A shallow clone, as in GitHub's checks.
        fetch = ["git", "fetch", "-q", "--depth=1", "origin", BEFORE]
        subprocess.run(fetch, cwd=REPOSITORY, check=True, timeout=60)
    go("start", "one", "--itself", BEFORE)
    go("older-settings", "one", json.dumps(OLDER))
    go("service", "one", "start")
    go("add", "one", "1", "--title", "A new version", "--label", "workflow::small")
    go("wait", "one", "1", "implement")
    app = tmp_path / "one" / "app"

    def update(*broken):
        tasks = (app / "tasks.yaml").read_text()
        go("push", "one", "1", "--version", ".", *broken, "--file", "tasks.yaml",
           "--text", tasks.replace("Use it.", "Use it well.").rstrip())  # fmt: skip
        go("end", "one", "1", "Built it.")
        go("wait", "one", "1", "Approve")
        go("merge", "one", "1")

    return app, update


def of_state(app, name):
    (found,) = (app.parent / "state" / "t3rig").glob(f"*{name}")
    return found


def status(app):
    return subprocess.run(
        ["git", "status", "--porcelain"], cwd=app, capture_output=True, text=True, check=True
    ).stdout


def test_this_version_takes_over_from_the_one_before(go, itself):
    app, update = itself
    update()
    go("wait", "one", "1", "closed", "--limit", "60")
    text = (app / "tasks.yaml").read_text()
    assert "max_parallel: 2" in text and "Use it well." in text
    assert status(app) == " M tasks.yaml\n"
    assert json.loads(of_state(app, ".settings.moved.json").read_text()) == OLDER
    assert not list((app.parent / "state" / "t3rig").glob("*.settings.json"))

    # A card whose merge changes tasks.yaml too, now with this version on both sides.
    page = f"http://127.0.0.1:{(app.parent / 'page.port').read_text()}/api/settings"
    body = json.dumps({"changes": {"max_parallel": 3}, "seen": {"max_parallel": 2}}).encode()
    headers = {"X-T3rig": "1", "Content-Type": "application/json"}
    urllib.request.urlopen(urllib.request.Request(page, body, headers), timeout=10).close()
    go("add", "one", "2", "--label", "workflow::small")
    go("wait", "one", "2", "implement")
    committed = subprocess.run(
        ["git", "show", "HEAD:tasks.yaml"], cwd=app, capture_output=True, text=True, check=True
    ).stdout
    go("push", "one", "2", "--file", "tasks.yaml",
       "--text", committed.replace("Build it.", "Build it well.").rstrip())  # fmt: skip
    go("end", "one", "2", "Built it.")
    go("wait", "one", "2", "Approve")
    go("merge", "one", "2")
    go("wait", "one", "2", "closed", "--limit", "60")
    text = (app / "tasks.yaml").read_text()
    assert "max_parallel: 3" in text and "Build it well." in text


@pytest.mark.parametrize("fails", ["polling", "starting"])
def test_the_version_before_comes_back_with_its_settings(go, itself, fails):
    app, update = itself
    before = (app / "tasks.yaml").read_bytes()
    update("--broken", fails)
    said = go("wait", "one", "1", "Needs answer", "--limit", "60")
    assert "Needs answer" in said
    assert (app / "tasks.yaml").read_bytes() == before and status(app) == ""
    assert json.loads(of_state(app, ".settings.json").read_text()) == OLDER
    moved = "Written into tasks.yaml: max_parallel is 2" in (app.parent / "t3rig.log").read_text()
    assert moved == (fails == "polling")
    assert "so the previous one runs again" in go("show", "one", "--full")
    assert not (app / "src" / "t3rig" / "folder.py").exists()


def test_the_stand_ins_for_systemd_know_only_their_own(go, tmp_path):
    go("start", "one")
    folder = tmp_path / "one"
    for command in (
        ["systemctl", "--user", "restart", "other"],
        ["systemctl", "restart", "t3rig"],
        ["systemd-run", "--user", "true"],
        ["uv", "sync"],
    ):
        result = subprocess.run(
            command, env=tryout.environment(folder), capture_output=True, text=True, timeout=20
        )
        assert result.returncode == 1 and "stand-in" in result.stderr
        assert shutil.which(command[0], path=tryout.environment(folder)["PATH"]).startswith(
            str(folder)
        )


def test_the_lead_asks_to_merge_and_the_operator_says_yes_on_the_page(go):
    """Also with a stop before the lead has the answer. A phone does it in the browser's tests."""
    go("start", "one")
    page = re.search(r"Pages: (\S+)", go("t3rig", "one", "run"))[1]
    go("add", "one", "1", "--title", "Say hello", "--label", "workflow::build")
    go("wait", "one", "1", "implement")
    go("push", "one", "1")
    go("end", "one", "1", "Built it.")
    go("wait", "one", "1", "review")
    go("end", "one", "1", "Looks right.")
    go("wait", "one", "1", "Approve")
    go("checks", "one", "1", "none")
    assert tryout.until(lambda: states(page) == {"Say hello": "Ready for you"}, 10), states(page)
    said = go("t3rig", "one", "ask", "--card", "1", typed=MERGE)
    number = int(re.search(r"has the id (\d+)", said)[1])
    with urllib.request.urlopen(f"{page}api/board", timeout=10) as reply:
        columns = json.load(reply)["columns"]
    (card,) = [card for column in columns for card in column["cards"]]
    (question,) = card["asks"][0]["round"]["mine"]
    assert (
        question["id"] == number and "The lead asks you 1 question. Ready for you" in card["need"]
    )
    given = {"id": number, "seen": question["version"], "choice": "Yes, merge it", "text": "Go!"}
    headers = {"X-T3rig": "1", "Content-Type": "application/json"}
    body = json.dumps({"answers": [given]}).encode()
    go("fail", "one", "send")  # The first try to tell the lead.
    request = urllib.request.Request(f"{page}api/questions/answers", body, headers)
    with urllib.request.urlopen(request, timeout=10) as reply:
        assert json.load(reply) == {"sent": [number], "refused": []}
    go("halt", "one")
    go("t3rig", "one", "run")
    told = f"t3rig questions --id {number}"
    assert tryout.until(lambda: told in go("show", "one", "--full"), 10)
    shown = go("t3rig", "one", "questions", "--id", str(number))
    for line in MERGE.splitlines():
        assert line in shown
    assert "Answered by the operator on the page" in shown and "> Yes, merge it\n>\n> Go!" in shown
    assert "answered by the operator already" in go(
        "t3rig", "one", "withdraw", str(number), fails=True
    )
    go("merge", "one", "1")
    go("wait", "one", "1", "closed")
    assert go("show", "one", "--full").count(told) == 1


MERGE = """### Question 1: May I merge https://github.invalid/example/app/pull/501?
For: operator, it goes live
Recommended: Yes, merge it. I read the diff.
Choices:
- Yes, merge it: it goes live at once
- No, not yet: the card waits in Approve

It changes one file."""


def test_an_answer_in_t3_and_a_project_without_a_lead(go):
    go("start", "one", "--no-lead")
    go("add", "one", "1", "--title", "Paint it")
    go("t3rig", "one", "run")
    go("wait", "one", "1", "ready-check")
    go("end", "one", "1", "### Question 1: Blue?\nRecommended: Yes", "--line", "")
    go("wait", "one", "1", "Needs answer")
    assert "With the operator: there's no lead" in go("t3rig", "one", "questions", "1")
    assert "has no lead" in go("t3rig", "one", "ask", typed=MERGE, fails=True)
    accept = ("answer", "1", "1", "--because", "docs", "--accept")
    assert "would be lost" in go("t3rig", "one", *accept, typed="Green", fails=True)
    go("say", "one", "1", "Blue it is")
    go("wait", "one", "1", "In progress")  # Its agent is at work before t3rig has seen why.
    assert "Answered by the operator in T3" in go("t3rig", "one", "questions", "1")


def test_a_tasks_yaml_that_git_is_writing_is_read_again(tmp_path):
    """What let `test_the_version_before_comes_back_with_its_settings` fail at random."""
    path = tmp_path / "tasks.yaml"
    path.write_text("")
    later = threading.Timer(0.3, lambda: path.write_text(tryout.TASKS))
    later.start()
    assert tryout.load(path).tracker.repo == tryout.REPO
    path.write_text("")
    with pytest.raises(tryout.TaskError, match="non-empty mapping"):
        tryout.load(path)
