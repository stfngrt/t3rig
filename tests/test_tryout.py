"""The try-outs' stand-ins, in `tryout.py`: one card from Ready to live, through the real `t3rig`
command and real git, so that they can't fall behind the code unnoticed."""

import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import tryout

REPOSITORY = Path(__file__).parents[1]


@pytest.fixture
def go(tmp_path, monkeypatch, capsys):
    """Runs a command as a tester would, and returns what it printed."""
    monkeypatch.setenv("T3RIG_TRYOUTS", str(tmp_path))
    names = set()

    def go(command, name, *args, fails=False):
        names.add(name)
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
