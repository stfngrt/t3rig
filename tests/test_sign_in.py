"""The T3 sign-in on the pages: when it needs the person, and renewing it. `conftest.py` keeps the
real one out of reach."""

import asyncio
import json
import os
import pwd
import subprocess
import threading
import time
import urllib.parse
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_paper import desk  # noqa: F401
from test_scheduler import runner  # noqa: F401

from t3rig import cli, mcp
from t3rig.page import FRAGMENTS, BoardServer, create_app
from t3rig.paper import gather
from t3rig.t3 import T3Error
from t3rig.threads import T3Code

DAY = 86400
SECRETS = ("pairing-secret", "oauth-secret", "old-token", "new-token")


class FakeT3:
    """T3's side of a sign-in, with a `t3` program that gives out the pairing code."""

    def __init__(self, credential, monkeypatch):
        self.credential = credential
        self.asked = []  # The access level of each sign-in.
        self.token = {"access_token": "new-token", "expires_in": 30 * DAY}
        self.status = {}  # By the end of the address.
        self.before_token = lambda: None
        home = Path(os.environ["HOME"])
        program = home / "bin" / "t3"
        program.write_text('#!/bin/sh\necho \'{"credential": "pairing-secret"}\'\n')
        (home / "t3" / "userdata").mkdir(parents=True)
        runtime = home / "t3" / "userdata" / "server-runtime.json"
        runtime.write_text('{"origin": "http://t3.invalid"}')
        monkeypatch.setattr(mcp, "_http", self.http)

    def http(self, url, data, headers, timeout=0):
        step = url.rpartition("/")[2]
        if step in self.status:
            words = " ".join(SECRETS)
            return self.status[step], {}, json.dumps({"error": words, "message": words})
        if step == "register":
            return 200, {}, '{"client_id": "c"}'
        if step == "decision":
            body = json.loads(data)
            assert body["decision"]["code"] == "pairing-secret"
            self.asked.append(body["decision"]["access"])
            query = {"state": body["authorization"]["state"], "code": "oauth-secret"}
            return 200, {}, json.dumps({"redirectTo": f"http://x/?{urllib.parse.urlencode(query)}"})
        assert step == "token"
        self.before_token()
        text = self.token if isinstance(self.token, str) else json.dumps(self.token)
        return 200, {}, text


@pytest.fixture
def t3(credential, monkeypatch):
    return FakeT3(credential, monkeypatch)


def lasting(credential, seconds, **fields):
    """Let the sign-in end this many seconds from now."""
    record = json.loads(credential.read_text()) | {"expires_at": time.time() + seconds} | fields
    credential.write_text(json.dumps(record))


class Pages:
    def __init__(self, scheduler, host="127.0.0.1", headers=None):
        self.server = BoardServer(scheduler, 30)
        headers = {"X-T3rig": "1"} if headers is None else headers
        app = create_app(self.server, host)
        self.http = TestClient(app, base_url=f"http://{host}", headers=headers)

    def get(self, path="/needs"):
        return self.http.get(path).text.partition("<main>")[2]

    def badge(self):
        return self.server.fragment("badge").strip()

    def renew(self, key=None, **more):
        key = mcp.read_sign_in().key if key is None else key
        return self.http.post("/api/sign-in/renew", json={"key": key} | more)

    def everything(self):
        paths = ["/", "/board", "/needs", "/settings", "/archive", "/cards/1", "/api/board"]
        shown = [self.http.get(p).text for p in paths + [f"/fragments/{n}" for n in FRAGMENTS]]
        return "\n".join([*shown, *(event["text"] for event in self.server.events)])


@pytest.fixture
def pages(runner):  # noqa: F811
    return Pages(runner)


def test_the_real_sign_in_is_out_of_reach():
    real = Path(pwd.getpwuid(os.getuid()).pw_dir)
    for path in (mcp.credential_path(), Path(os.environ["T3CODE_HOME"]), Path.home()):
        assert not path.is_relative_to(real / ".config") and not path.is_relative_to(real / ".t3")
        assert path != real
    assert subprocess.run(["t3", "--version"], capture_output=True).returncode == 1


# When it needs the person.


def test_more_than_three_days_left_is_only_on_the_settings_page(pages, credential):
    lasting(credential, 3 * DAY + 60)
    assert "T3 sign-in" not in pages.get() and "data-renew=" not in pages.get()
    assert "Nothing needs you right now" in pages.get() and pages.badge() == ""
    assert "All clear" in pages.get("/board")
    ends = datetime.now() + timedelta(days=3, seconds=60)
    shown = pages.get("/settings")
    assert "Access level <b>auto</b>" in shown and "data-renew=" in shown
    assert f"Lasts until <b>{ends.day} {ends:%B, }" in shown


@pytest.mark.parametrize(("left", "word"), [(2 * DAY, "ends"), (-60, "ended"), (-9 * DAY, "ended")])
def test_from_three_days_before_it_needs_you(pages, credential, left, word):
    lasting(credential, left)
    ends = datetime.fromtimestamp(time.time() + left)
    title = f"T3 sign-in {word} {ends.day} {ends:%B}"
    shown = pages.get()
    assert f"<h2>{title}</h2>" in shown and "data-renew=" in shown
    assert "Nothing needs you right now" not in shown
    assert pages.badge() == '<b class="badge">1</b>'
    board = pages.get("/board")
    assert title in board and "All clear" not in board and "need you" not in board
    assert "data-renew=" in pages.get("/settings")
    assert "sign" not in pages.http.get("/api/board").text


def test_it_comes_first_and_the_cards_are_counted_apart(pages, credential):
    pages.server.step()
    pages.server.scheduler.t3.threads[0]["pendingRequestCount"] = 1
    pages.server.step()
    lasting(credential, DAY)
    shown = pages.get()
    assert shown.index("T3 sign-in ends") < shown.index('data-unit="1"')
    assert ">2<" in pages.badge() and "1 card needs you · T3 sign-in ends" in pages.get("/board")


def spoil(credential, how):
    if how == "missing":
        credential.unlink()
    elif how == "open":
        credential.chmod(0o644)
    elif how == "level":
        lasting(credential, 30 * DAY, access="root")
    else:
        credential.write_text(how)


BROKEN = [
    ("missing", "not signed in"),
    ("open", "readable by others"),
    ("level", "access level of the T3 sign-in isn&#39;t known"),
    ("{", "can&#39;t be read"),
    ("[]", "can&#39;t be read"),
    ('{"expires_at": NaN, "origin": "o", "access_token": "old-token"}', "can&#39;t be read"),
    ('{"expires_at": 1e99, "origin": "o", "access_token": "old-token"}', "can&#39;t be read"),
    ('{"expires_at": 9e9, "access_token": "old-token"}', "can&#39;t be read"),
    (
        '{"expires_at": 9e9, "origin": "o", "access": "auto", "access_token": "old-token\\nx"}',
        "can&#39;t be read",
    ),
]


@pytest.mark.parametrize(("how", "why"), BROKEN)
def test_without_a_usable_credential_there_is_only_the_command(pages, credential, t3, how, why):
    spoil(credential, how)
    for path in ("/needs", "/settings"):
        shown = pages.get(path)
        assert why in shown and "t3rig login --access &lt;level&gt;" in shown
        assert "data-renew=" not in shown
    assert ">1<" in pages.badge() and "T3 sign-in can&#39;t be used" in pages.get("/board")
    refused = pages.renew("")
    assert refused.status_code == 502 and "t3rig login --access" in refused.json()["detail"]
    with pytest.raises(T3Error) if how != "level" else nullcontext():
        mcp.load_credential()  # So no request is made with it, whose error could repeat it.
    assert t3.asked == [] and not any(secret in pages.everything() for secret in SECRETS)


def test_the_paper_leaves_it_out(desk, credential):  # noqa: F811
    lasting(credential, -60)
    assert "sign-in" not in json.dumps(gather(desk, datetime.now().astimezone()), default=str)


def test_times_are_in_the_computers_time_zone(pages, credential, monkeypatch, capsys):
    ends = datetime.fromisoformat("2030-01-01T23:30:00+00:00").timestamp()
    lasting(credential, 0, expires_at=ends)
    monkeypatch.setattr(cli, "login", lambda access: {"origin": "o", "access": access} | record)
    record = {"expires_at": ends}
    try:
        for zone, day in (("UTC0", 1), ("XXX-2", 2)):
            monkeypatch.setenv("TZ", zone)
            time.tzset()
            cli.main(["login", "--access", "auto"])
            assert f"until 2030-01-0{day}" in capsys.readouterr().out
            assert f"<b>{day} January, " in pages.get("/settings")
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


# Renewing.


@pytest.mark.parametrize("access", mcp.ACCESS_LEVELS)
def test_renewing_keeps_the_access_level(pages, credential, t3, access):
    lasting(credential, 2 * DAY, access=access)
    said = pages.renew()
    assert said.status_code == 200 and "lasts until" in said.text
    record = json.loads(credential.read_text())
    assert (record["access_token"], record["access"]) == ("new-token", access)
    assert t3.asked == [access] and credential.stat().st_mode & 0o077 == 0
    assert "T3 sign-in" not in pages.get() and pages.badge() == ""
    assert not any(secret in said.text + pages.everything() for secret in SECRETS)


def test_a_request_cant_name_a_higher_level(pages, credential, t3):
    lasting(credential, DAY, access="auto-accept-edits")
    more = {"access": "full-access", "level": "full-access", "mode": "full-access"}
    key = mcp.read_sign_in().key
    path = "/api/sign-in/renew?access=full-access"
    assert pages.http.post(path, json={"key": key} | more).status_code == 200
    assert t3.asked == ["auto-accept-edits"]
    assert json.loads(credential.read_text())["access"] == "auto-accept-edits"


def test_a_double_click_renews_once(pages, credential, t3):
    lasting(credential, DAY)
    key, answers = mcp.read_sign_in().key, []
    under_way, go_on = threading.Event(), threading.Event()

    def hold():
        under_way.set()
        assert go_on.wait(10)

    t3.before_token = hold
    with pages.server.lock:  # A poll that takes long holds up neither.
        clicks = [
            threading.Thread(target=lambda: answers.append(pages.renew(key).status_code))
            for _ in range(2)
        ]
        for click in clicks:
            click.start()
        assert under_way.wait(10)
        time.sleep(0.2)
        go_on.set()
        for click in clicks:
            click.join(10)
    assert answers == [200, 200] and t3.asked == ["auto"]
    assert pages.renew(key).status_code == 200 and t3.asked == ["auto"]  # From an old page.
    assert pages.renew().status_code == 200 and t3.asked == ["auto", "auto"]  # On purpose.


def test_a_sign_in_from_the_terminal_meanwhile_wins(pages, credential, t3):
    lasting(credential, DAY, access="full-access")
    lower = {"access": "approval-required", "access_token": "theirs"}
    t3.before_token = lambda: lasting(credential, 20 * DAY, **lower)
    assert pages.renew().status_code == 200
    record = json.loads(credential.read_text())
    assert (record["access"], record["access_token"]) == ("approval-required", "theirs")


@pytest.mark.parametrize(
    ("status", "token", "why"),
    [
        ({"register": 500}, None, "HTTP 500"),
        ({"decision": 403}, None, "HTTP 403"),
        ({"token": 400}, None, "HTTP 400"),
        ({}, {"access_token": "new-token"}, "odd reply"),
        ({}, {"access_token": "new-token", "expires_in": 0}, "odd reply"),
        ({}, {"access_token": "new-token", "expires_in": "oauth-secret"}, "odd reply"),
        ({}, '{"access_token": "new-token", "expires_in": NaN}', "odd reply"),
        ({}, '{"access_token": "new-token", "expires_in": 1e99}', "odd reply"),
        ({}, {"access_token": None, "expires_in": 60}, "odd reply"),
        ({}, {"access_token": "", "expires_in": 60}, "odd reply"),
        ({}, {"access_token": "new-token\nx", "expires_in": 60}, "odd reply"),
        ({}, {"access_token": "new-token x", "expires_in": 60}, "odd reply"),
        ({}, {"access_token": "new-tokené", "expires_in": 60}, "odd reply"),
        ({}, {"expires_in": 60}, "odd reply"),
        ({}, "pairing-secret new-token", "odd reply"),
        ({}, "[]", "odd reply"),
    ],
)
def test_a_failed_renewal_keeps_the_old_one(pages, credential, t3, capfd, status, token, why):
    lasting(credential, DAY)
    before = credential.read_bytes()
    t3.status, t3.token = status, token or t3.token
    said = pages.renew()
    assert said.status_code == 502 and why in said.json()["detail"]
    assert credential.read_bytes() == before and list(credential.parent.iterdir()) == [credential]
    assert "T3 sign-in ends" in pages.get() and why in pages.server.events[0]["text"]
    assert cli.main(["login", "--access", "auto"]) == 1  # The same goes for the terminal.
    assert credential.read_bytes() == before
    printed = "".join(capfd.readouterr())
    assert why in printed
    assert not any(secret in said.text + printed + pages.everything() for secret in SECRETS)


def test_t3_is_gone_or_the_credential_cant_be_saved(pages, credential, t3, monkeypatch):
    before = credential.read_bytes()

    def broken(*args):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(mcp.os, "replace", broken)
        assert "No space left" in pages.renew().json()["detail"]
    assert list(credential.parent.iterdir()) == [credential]
    (Path(os.environ["T3CODE_HOME"]) / "userdata" / "server-runtime.json").unlink()
    assert "can't find a running T3" in pages.renew().json()["detail"]
    assert credential.read_bytes() == before


def test_only_the_page_on_this_machine_can_renew(runner, credential, t3):  # noqa: F811
    lasting(credential, DAY)
    before = credential.read_bytes()
    away = Pages(runner, host="10.0.0.2")
    for refused in (away, Pages(runner, headers={}), Pages(runner, headers={"X-T3rig": "0"})):
        assert refused.renew().status_code == 403
    assert credential.read_bytes() == before and t3.asked == []
    for path in ("/needs", "/settings"):
        shown = away.get(path)
        assert "t3rig login --access auto" in shown and "<button" not in shown


# What's running uses the new one.


def test_a_running_t3rig_uses_the_new_sign_in(pages, credential, t3, monkeypatch):
    tokens = []

    class Client:
        def __init__(self, origin, token):
            self.token = token

        def call(self, tool, **arguments):
            tokens.append(self.token)
            return {}

    code = T3Code(connect=lambda: Client("o", mcp.load_credential()["access_token"]))
    code.settle("a")
    code.settle("a")
    pages.renew()
    code.settle("a")
    record = json.loads(credential.read_text()) | {"access_token": "from-the-terminal"}
    mcp._save_credential(credential, record)  # As `t3rig login` does.
    code.settle("a")
    assert tokens == ["old-token", "old-token", "new-token", "from-the-terminal"]
    credential.unlink()
    with pytest.raises(T3Error, match="not signed in"):
        code.settle("a")


def test_the_entry_goes_away_before_the_first_poll_that_works(pages, credential, t3):
    """An open page gets the entry's part from t3rig as soon as it starts, unlike the cards."""
    lasting(credential, -60)

    async def first():
        async def connected():
            return False

        stream = pages.server.stream(connected)
        sent = [await anext(stream) for _ in range(len(FRAGMENTS) - 1)]
        await stream.aclose()
        return next(text for text in sent if text.startswith("event: renew\n"))

    assert not pages.server.has_board()
    assert "T3 sign-in ended" in asyncio.run(first())
    pages.renew()
    assert not pages.server.has_board() and "sign-in" not in asyncio.run(first())
