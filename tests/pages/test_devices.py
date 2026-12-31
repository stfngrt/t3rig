"""Pairing a device, and what the network address gives away without: nothing."""

import json
import logging
import re
import socket
import sqlite3
import threading
import time
from contextlib import closing, contextmanager

import httpx2
import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.routing import Mount

from t3rig import cli
from t3rig.config.project import load_project
from t3rig.pages import app, guard, serving
from t3rig.pages.app import create_app
from t3rig.pages.devices import CODE_SECONDS, UNUSED_SECONDS, Devices, describe, new_code
from t3rig.pages.guard import cookie_name
from t3rig.pages.page import BoardServer
from t3rig.pages.serving import page_file, serve
from t3rig.store import decisions
from t3rig.store.state import running, save_state, single_runner
from t3rig.t3.threads import TaskError
from t3rig.work.scheduler import state_file
from tests.work.test_scheduler import EXAMPLE, runner  # noqa: F401

AWAY = "192.0.2.10"
CHANGE = {"X-T3rig": "1"}
IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like "
    "Gecko) Version/26.0 Mobile/15E148 Safari/604.1"
)


class Rig:
    """A t3rig that also has a network address, and a clock that the test moves."""

    def __init__(self, scheduler):
        self.scheduler, self.state, self.later = scheduler, scheduler.path, 0
        self.start()

    def start(self):
        self.server = BoardServer(self.scheduler, 30)
        self.server.devices = Devices(self.state, lambda: time.time() + self.later)
        self.server.network = f"http://{AWAY}:8765/"
        self.app = create_app(self.server, AWAY)

    def browser(self, **headers):
        """A new one, at the network address."""
        headers = CHANGE | {"User-Agent": IPHONE} | headers
        return TestClient(self.app, base_url=f"http://{AWAY}:8765", headers=headers)

    def paired(self):
        client = self.browser()
        assert enter(client, new_code(self.state)).status_code == 204
        return client


def enter(client, code):
    return client.post("/api/pair", json={"code": code})


@pytest.fixture
def rig(runner):  # noqa: F811
    runner.tick()
    return Rig(runner)


def routes(routes_):
    """Every route of the app, those of included routers too."""
    for route in routes_:
        if hasattr(route, "original_router"):
            yield from routes(route.original_router.routes)
        elif isinstance(route, Mount):
            for file in ("app.js", "board.js", "htmx.min.js", "missing.js"):
                yield f"{route.path}/{file}", {"GET", "HEAD"}
        else:
            yield route.path, route.methods  # Fails for a kind that isn't known here.


def everything(app):
    found = [(re.sub(r"\{\w+\}", "1", path), m) for path, ms in routes(app.routes) for m in ms]
    names = [("/fragments/board", "GET"), ("/fragments/needs", "GET")]
    odd = [("/", "PUT"), ("/", "OPTIONS"), ("/no/such/page", "GET"), ("//board", "GET")]
    static = [("/static/../api/board", "GET"), ("/static/page.css/", "GET"), ("/Board", "GET")]
    return found + names + odd + static


def test_without_pairing_no_address_gives_anything_away(rig):
    assert {"/api/board", "/api/stream", "/api/cards/1/move", "/docs", "/static/app.js"} <= {
        path for path, _ in everything(rig.app)
    }
    reached = []
    code_page = rig.browser().get("/").text
    project = rig.scheduler.project.tracker.repo
    assert "t3rig pair" in code_page
    assert project not in code_page and project.rpartition("/")[2] not in code_page
    rig.server.log = reached.append
    board, before = rig.scheduler.board, rig.state.read_bytes()
    row, notes = board.rows["1"], json.dumps(board.notes)
    stale = {"Cookie": f"{cookie_name(rig.state)}=made-up"}
    for headers in ({}, stale):
        client = rig.browser(**headers)
        for path, method in everything(rig.app):
            answer = client.request(method, path)
            assert answer.status_code == 401, (method, path)
            assert answer.text == ("" if method == "HEAD" else code_page), (method, path)
            assert "set-cookie" not in answer.headers
            assert answer.headers["cache-control"] == "no-store"
    assert (board.rows["1"], json.dumps(board.notes)) == (row, notes)
    assert rig.state.read_bytes() == before and not reached
    # All that's open besides: the look and the script of the page for the code.
    loads = set(re.findall(r'(?:src|href)="([^"]+)"', code_page))
    loads |= {"/static/figtree.woff2"}  # From its styles.
    assert loads == set(guard.OPEN)
    assert all(client.get(path).status_code == 200 for path in loads)
    assert client.post("/static/page.css").status_code == 401


def test_a_change_without_the_header_is_refused_everywhere(rig):
    here = TestClient(rig.app, base_url="http://127.0.0.1:8765")
    for client in (rig.browser(), rig.paired(), here):
        client.headers.pop("X-T3rig", None)
        for path, method in everything(rig.app):
            if method not in ("GET", "HEAD"):
                assert client.request(method, path).status_code == 403, (method, path)
    assert enter(client, "x").status_code == 403


def test_a_paired_device_can_do_everything(rig):
    client = rig.paired()
    title = rig.scheduler.board.rows["1"].title
    assert title in client.get("/board").text and client.get("/api/board").json()["columns"]
    assert client.get("/static/app.js").status_code == 200
    body = {"changes": {"wake_lead_minutes": 5}}
    assert client.post("/api/settings", json=body).status_code == 200
    assert "\nwake_lead_minutes: 5\n" in rig.scheduler.project.source.read_text()
    for what in ("Blue", "Green"):
        decisions.write(rig.state, rig.scheduler.clock(), what, "yes")
    assert client.post("/api/decisions/1/correct", json={"text": "Red"}).status_code == 200
    assert client.post("/api/decisions/2/remove").status_code == 200
    page = client.get("/decisions").text
    assert "<b>Red</b>" in page and "Green" not in page
    move = {"from": "running", "to": "ready"}
    assert client.post("/api/cards/1/move", json=move).status_code == 200
    assert "On iPhone, Safari" in client.get("/decisions/3").text
    assert client.get("/api/pair").status_code == 204  # What the page for the code asks.
    assert rig.browser().get("/api/pair").status_code == 401


def test_the_cookie(rig):
    client = rig.browser()
    first = enter(client, new_code(rig.state)).headers["set-cookie"]
    # Renewed with each use, or the browser would drop it 90 days after pairing.
    for cookie in (first, client.get("/board").headers["set-cookie"]):
        name, _, value = cookie.partition(";")[0].partition("=")
        assert name == cookie_name(rig.state) and len(value) >= 43  # 256 bits.
        parts = {x.strip().lower() for x in cookie.split(";")[1:]}
        assert {"httponly", "samesite=strict", "path=/", f"max-age={UNUSED_SECONDS}"} <= parts
        assert not any(part.startswith("domain") for part in parts)


def test_each_project_has_its_own_cookie(tmp_path):
    assert cookie_name(tmp_path / "tasks-1.json") != cookie_name(tmp_path / "tasks-2.json")


def test_a_code_is_random_and_forgiving(rig):
    codes = {new_code(rig.state) for _ in range(50)}
    assert len(codes) == 50 and all(re.fullmatch(r"[0-9A-Z]{5}-[0-9A-Z]{5}", x) for x in codes)
    code = new_code(rig.state)
    typed = f" {code.replace('-', ' ').lower().replace('0', 'o').replace('1', 'l')} "
    assert enter(rig.browser(), typed).status_code == 204


def test_a_code_works_once(rig):
    code = new_code(rig.state)
    assert enter(rig.browser(), code).status_code == 204
    other = rig.browser()
    assert enter(other, code).status_code == 403 and other.get("/").status_code == 401


def test_the_fifth_wrong_try_ends_the_code(rig):
    code = new_code(rig.state)
    for _ in range(4):
        assert enter(rig.browser(), "WRONG-WRONG").status_code == 403
    assert enter(rig.browser(), code).status_code == 204  # Four are fine.
    code = new_code(rig.state)
    for _ in range(5):  # Each from another device.
        assert enter(rig.browser(), "WRONG-WRONG").status_code == 403
    assert enter(rig.browser(), code).status_code == 403


def test_tries_at_once_all_count(rig):
    new_code(rig.state)
    tries = [
        threading.Thread(target=rig.server.devices.pair, args=("WRONG", "x")) for _ in range(4)
    ]
    for one in tries:
        one.start()
    for one in tries:
        one.join()
    with closing(sqlite3.connect(rig.state.with_suffix(".db"))) as db:
        assert db.execute("SELECT wrong FROM pairing").fetchall() == [(4,)]


def test_a_code_ends_after_ten_minutes_and_when_theres_a_newer_one(rig):
    code = new_code(rig.state)
    rig.later = CODE_SECONDS + 1
    assert enter(rig.browser(), code).status_code == 403
    rig.later = 0
    assert enter(rig.browser(), code).status_code == 403  # Also if the clock is set back.
    old, new = new_code(rig.state), new_code(rig.state)
    assert enter(rig.browser(), old).status_code == 403
    assert enter(rig.browser(), new).status_code == 204


def test_a_badly_formed_code_never_comes_back(rig):
    code = new_code(rig.state)
    client = rig.browser()
    bodies = [f'{{"code": ["{code}"]}}', f'{{"cod": "{code}"}}', f'"{code}"', f"{code}", "[" * 900]
    bodies += [f'{{"code": "{code}{"x" * 2000}"}}', f'{{"{code}": 1}}', '{"code": " "}', ""]
    for body in bodies:
        answer = client.post("/api/pair", content=body)
        assert answer.status_code == 400 and code not in answer.text, body
    odd = client.post("/api/pair", content=json.dumps({"code": f"{code}\ud83d"}))
    assert odd.status_code == 403 and code not in odd.text
    assert enter(client, code).status_code == 204  # Only the last of these was a try.


def test_a_pairing_ends_after_90_days_without_use(rig):
    used, unused = rig.paired(), rig.paired()
    rig.later = UNUSED_SECONDS - 100
    assert used.get("/").status_code == 200
    rig.later = UNUSED_SECONDS + 100
    assert used.get("/").status_code == 200 and unused.get("/").status_code == 401
    assert len(rig.server.devices.listed()) == 1
    rig.start()
    assert used.get("/").status_code == 200 and unused.get("/").status_code == 401


def test_a_device_stays_paired_after_a_restart(rig):
    client = rig.paired()
    rig.start()
    again = rig.browser(Cookie="; ".join(f"{k}={v}" for k, v in client.cookies.items()))
    assert again.get("/board").status_code == 200
    rig.server.devices.remove(1)
    rig.start()
    assert again.get("/board").status_code == 401


def test_the_settings_list_the_devices_and_remove_one(rig):
    client, other = rig.paired(), rig.paired()
    shown = client.get("/settings").text
    assert shown.count("<b>iPhone, Safari</b>") == 2 and "last used just now" in shown
    assert client.post("/api/devices/remove", json={"id": 2}).status_code == 200
    assert other.get("/settings").status_code == 401
    assert client.get("/settings").text.count("data-remove") == 1
    here = TestClient(rig.app, base_url="http://127.0.0.1:8765")
    assert here.get("/settings").text.count("data-remove") == 1
    rig.server.network = None
    client.post("/api/devices/remove", json={"id": 1})
    assert "Paired devices" not in here.get("/settings").text


def test_a_devices_name_is_only_words_we_know():
    assert describe(IPHONE) == "iPhone, Safari"
    windows = "Mozilla/5.0 (Windows NT 10.0; Win64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"
    assert describe(windows) == "Windows, Chrome"
    assert describe(f"{windows} Edg/140.0") == "Windows, Edge"
    assert describe("Mozilla/5.0 (Android 16; Mobile) Firefox/140.0") == "Android, Firefox"
    assert describe("<script>x</script>") == "Unknown device, unknown browser"


# What other websites and made-up headers can do.


def test_another_website_cant_use_a_pairing(rig):
    here = TestClient(rig.app, base_url="http://127.0.0.1:8765", headers=CHANGE)
    for client, own in ((rig.paired(), f"http://{AWAY}:8765"), (here, "http://127.0.0.1:8765")):
        almost = (own + "0", own[:-5], own.replace(":", "s:", 1))
        for origin in ("http://evil.example", "null", *almost):
            for send in (client.get, client.post):
                assert send("/api/pause", headers={"Origin": origin}).status_code == 403, origin
        assert client.post("/api/pause", headers={"Origin": own}).status_code == 200
        assert client.post("/api/pause").status_code == 200  # Such as the lead's `curl`.
    code = new_code(rig.state)
    evil = {"Origin": "http://evil.example"}
    answer = rig.browser().post("/api/pair", json={"code": code}, headers=evil)
    assert answer.status_code == 403 and "set-cookie" not in answer.headers


def test_each_address_has_its_own_host_names(rig):
    away, here = rig.paired(), TestClient(rig.app, base_url="http://127.0.0.1:8765")
    for host in ("evil.example", "127.0.0.1:8765", "localhost", "", f"{AWAY}.evil.example"):
        assert away.get("/", headers={"Host": host}).status_code == 400, host
    for host in ("evil.example", f"{AWAY}:8765", f"{AWAY}", ""):
        assert here.get("/", headers={"Host": host}).status_code == 400, host
    for host in ("127.0.0.1", "LOCALHOST:8765", "[::1]:8765"):
        assert here.get("/", headers={"Host": host}).status_code == 200, host


def test_on_this_computer_nobody_pairs(rig):
    here = TestClient(rig.app, base_url="http://127.0.0.1:8765", headers=CHANGE)
    answer = here.get("/board")
    assert answer.status_code == 200 and "set-cookie" not in answer.headers
    assert TestClient(rig.app, base_url="http://[::1]:8765").get("/board").status_code == 200
    assert TestClient(rig.app, base_url="http://127.0.0.2:8765").get("/").status_code == 400
    assert here.post("/api/pause").status_code == 200


# On real sockets.


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as free:
        return free.getsockname()[1]


@contextmanager
def served(rig, monkeypatch, host="127.0.0.2"):
    """The real server in a thread, at both addresses. Yields its local address."""
    monkeypatch.setattr(serving, "RETRY_SECONDS", 0.05)
    monkeypatch.setattr(serving, "BoardServer", lambda *_: rig.server)
    started = []
    rig.started = started
    real = serving._Uvicorn

    def keep(*args):
        started.append(real(*args))
        return started[0]

    monkeypatch.setattr(serving, "_Uvicorn", keep)
    port = free_port()
    thread = threading.Thread(target=serve, args=(rig.scheduler, 60, host, port), daemon=True)
    thread.start()
    until(lambda: started and started[0].started)
    try:
        yield port
    finally:
        rig.server.stop()
        started[0].should_exit = True
        thread.join(10)
        assert not thread.is_alive()


def until(holds, seconds=10):
    deadline = time.monotonic() + seconds
    while not (found := holds()):
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return found


def answers(address):
    try:
        return httpx2.get(address).status_code
    except httpx2.TransportError:
        return None


def test_made_up_proxy_headers_change_nothing(rig, monkeypatch):
    made_up = {
        "X-Forwarded-For": "127.0.0.1",
        "Forwarded": "for=127.0.0.1;host=127.0.0.1;by=127.0.0.1",
        "X-Forwarded-Host": "127.0.0.1",
        "X-Real-IP": "127.0.0.1",
    }
    with served(rig, monkeypatch) as port:
        until(lambda: answers(f"http://127.0.0.2:{port}/") == 401)
        for path in ("/", "/api/board", "/api/stream"):
            answer = httpx2.get(f"http://127.0.0.2:{port}{path}", headers=made_up)
            assert answer.status_code == 401 and "t3rig pair" in answer.text
        host = made_up | {"Host": f"127.0.0.1:{port}"}
        assert httpx2.get(f"http://127.0.0.2:{port}/", headers=host).status_code == 400
        assert httpx2.get(f"http://127.0.0.1:{port}/", headers=made_up).status_code == 200


def test_the_guard_doesnt_rely_on_uvicorns_setting(rig):
    """With uvicorn's own `proxy_headers`, which is on by default."""
    port = free_port()
    app = create_app(rig.server, "127.0.0.2")
    server = uvicorn.Server(uvicorn.Config(app, "127.0.0.2", port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until(lambda: server.started)
    try:
        for name in ("X-Forwarded-For", "Forwarded"):
            answer = httpx2.get(f"http://127.0.0.2:{port}/", headers={name: "127.0.0.1"})
            assert answer.status_code == 401
    finally:
        server.should_exit = True
        thread.join(10)


def test_t3rig_starts_without_the_network_address_and_takes_it_later(rig, monkeypatch):
    real, there = serving.addresses, []

    def addresses(host, port):
        if not there:
            raise OSError("Cannot assign requested address")
        return real(host, port)

    monkeypatch.setattr(serving, "addresses", addresses)
    said = []
    rig.scheduler.out = rig.server.print = said.append
    with served(rig, monkeypatch) as port:
        until(lambda: rig.server.checked)  # It polls, and serves here.
        assert answers(f"http://127.0.0.1:{port}/") == 200
        assert answers(f"http://127.0.0.2:{port}/") is None
        about = json.loads(page_file(rig.state).read_text())
        assert about["address"] == f"http://127.0.0.2:{port}/" and not about["there"]
        time.sleep(0.3)  # Several tries.
        assert len([x for x in said if "will keep trying" in x]) == 1
        there.append(True)
        until(lambda: answers(f"http://127.0.0.2:{port}/") == 401)
        assert json.loads(page_file(rig.state).read_text())["there"]


def test_a_name_that_isnt_found_stops_nothing(rig, monkeypatch):
    said = []
    rig.server.print = said.append
    with served(rig, monkeypatch, host="rig.invalid") as port:
        until(lambda: any("will keep trying" in x for x in said))
        assert answers(f"http://127.0.0.1:{port}/") == 200


def test_a_port_thats_taken_only_there(rig, monkeypatch):
    port = free_port()
    monkeypatch.setattr(f"{__name__}.free_port", lambda: port)
    with socket.create_server(("127.0.0.2", port)) as taken:
        with served(rig, monkeypatch):
            assert answers(f"http://127.0.0.1:{port}/") == 200
            taken.close()
            until(lambda: answers(f"http://127.0.0.2:{port}/") == 401)


def named(monkeypatch, *ips):
    """`rig.test` stands for these, which the test can change. Other names are as they are."""
    real, now = socket.getaddrinfo, list(ips)

    def getaddrinfo(host, port, *args, **more):
        if host != "rig.test" or more.get("flags"):
            return real(host, port, *args, **more)
        return [x for ip in now for x in real(ip, port, type=socket.SOCK_STREAM)]

    monkeypatch.setattr(serving.socket, "getaddrinfo", getaddrinfo)
    return now


def test_a_name_is_served_at_all_its_addresses_also_later_ones(rig, monkeypatch):
    # This computer has only loopback addresses for sure, so here two of them don't count as such.
    real = serving.plain_ip
    lan = {"127.0.0.2": "192.0.2.2", "127.0.0.3": "192.0.2.3", "127.0.0.4": "192.0.2.4"}
    monkeypatch.setattr(serving, "plain_ip", lambda ip: real(lan.get(ip, ip)))
    now = named(monkeypatch, "127.0.1.1", "127.0.0.2", "127.0.0.3", "127.0.0.2")
    said = []
    rig.server.print = said.append
    rig.app = create_app(rig.server, "rig.test")

    def at(ip):
        try:
            return httpx2.get(f"http://{ip}:{port}/", headers={"Host": "rig.test"}).status_code
        except httpx2.TransportError:
            return None

    with served(rig, monkeypatch, host="rig.test") as port:
        until(lambda: at("127.0.0.2") == at("127.0.0.3") == 401)
        assert at("127.0.1.1") is None and at("127.0.0.4") is None
        now.append("127.0.0.4")  # Such as IPv4, which came up after IPv6.
        until(lambda: at("127.0.0.4") == 401)
        assert at("127.0.0.2") == 401
    where = [x.partition(" (")[2] for x in said if x.startswith("Pages for")]
    assert where == ["on 127.0.0.2, 127.0.0.3)", "on 127.0.0.4)"]


def test_a_name_that_only_this_computer_reaches_counts_as_not_there(rig, monkeypatch):
    named(monkeypatch, "127.0.1.1")
    said = []
    rig.server.print = said.append
    with served(rig, monkeypatch, host="rig.test") as port:
        until(lambda: any("only for 127.0.1.1, which no other device" in x for x in said))
        time.sleep(0.2)
        assert answers(f"http://127.0.1.1:{port}/") is None
        assert not json.loads(page_file(rig.state).read_text())["there"]
    assert len([x for x in said if "will keep trying" in x]) == 1


def stuck(server, ip, port, cookie, which):
    """A connection with a request that never ends by itself: its body doesn't come, or its answers
    aren't read."""
    path = {"pair": "/api/pair", "body": "/api/settings"}.get(which)
    connection = socket.create_connection((ip, port))
    head = f"HTTP/1.1\r\nHost: {ip}:{port}\r\nX-T3rig: 1\r\n{cookie}"
    if path:
        connection.sendall(f"POST {path} {head}Content-Length: 50\r\n\r\n".encode())
    else:
        connection.sendall(f"GET /static/htmx.min.js {head}\r\n".encode() * 60)

    def requests():
        return {key for key, (what, *_) in list(server.work.items()) if "/" in what}

    def hangs():
        before = requests()
        if not path:  # Whether an answer is stuck shows only after a while.
            time.sleep(0.5)
        return before & requests()

    until(hangs)
    return connection


@pytest.mark.parametrize(
    ("ip", "which"),
    [
        ("127.0.0.1", "unread"),
        ("127.0.0.2", "body"),
    ],
)
def test_a_stuck_request_doesnt_keep_t3rig_from_stopping(rig, monkeypatch, capfd, ip, which):
    monkeypatch.setattr(serving, "CUT_SECONDS", 0.5)
    said = []
    rig.server.print = said.append
    with served(rig, monkeypatch) as port:
        away = f"http://127.0.0.2:{port}"
        until(lambda: answers(away) == 401)
        cookie = ""
        if ip == "127.0.0.2":
            with httpx2.Client(base_url=away, headers=CHANGE) as client:
                enter(client, new_code(rig.state))
                ((name, token),) = client.cookies.items()
            cookie = f"Cookie: {name}={token}\r\n"
        connection = stuck(rig.server, ip, port, cookie, which)
        began = time.monotonic()
    assert time.monotonic() - began < 8  # `served` stops it, with the connection still open.
    connection.close()
    path = "POST /api/settings" if which == "body" else "GET /static/"
    assert len([x for x in said if x.startswith("Cut off") and path in x]) == 1, said
    assert capfd.readouterr().err == ""  # No long Python error.


def test_only_the_requests_that_are_cut_off_are_named(rig, monkeypatch, capfd):
    monkeypatch.setattr(serving, "CUT_SECONDS", 0.5)
    said = []
    rig.server.print = said.append
    with rig.server.at_work("a poll"), served(rig, monkeypatch) as port:
        until(lambda: answers(f"http://127.0.0.2:{port}/") == 401)
        away = stuck(rig.server, "127.0.0.2", port, "", "pair")
        here = stuck(rig.server, "127.0.0.1", port, "", "body")
    away.close()
    here.close()
    assert [x.partition(": ")[2] for x in said if x.startswith("Cut off")] == [
        "POST /api/pair",
        "POST /api/settings",
    ]
    assert capfd.readouterr().err == ""  # No long Python error.


def test_an_unfinished_pairing_request_is_ended_while_t3rig_runs(rig, monkeypatch):
    monkeypatch.setattr(guard, "BODY_SECONDS", 1)
    with served(rig, monkeypatch) as port:
        until(lambda: answers(f"http://127.0.0.2:{port}/") == 401)
        phone = stuck(rig.server, "127.0.0.2", port, "", "pair")
        phone.settimeout(5)
        assert phone.recv(1000).startswith(b"HTTP/1.1 400")
        phone.close()


def test_a_poll_that_waited_for_the_lock_doesnt_start_during_a_stop(rig, monkeypatch):
    polls = []
    monkeypatch.setattr(rig.scheduler, "tick", lambda: polls.append(1))
    with rig.server.lock:  # As a change from the page holds it.
        poll = threading.Thread(target=rig.server.step)
        poll.start()
        time.sleep(0.2)
        rig.server.stop()
    poll.join(5)
    assert not poll.is_alive() and not polls


def test_a_change_under_way_is_finished_and_none_starts_during_a_stop(rig, monkeypatch):
    monkeypatch.setattr(serving, "CUT_SECONDS", 0.2)
    going, go_on, moved = threading.Event(), threading.Event(), []

    def move(card, state):
        going.set()
        assert go_on.wait(10)
        moved.append(state)

    replies = []
    with served(rig, monkeypatch) as port:
        until(lambda: rig.server.checked and not rig.server.work)  # A poll moves cards too.
        monkeypatch.setattr(rig.scheduler, "move", move)

        def ask():
            url = f"http://127.0.0.1:{port}/api/cards/1/move"
            body = {"to": "done", "from": rig.scheduler.board.rows["1"].state}
            replies.append(httpx2.post(url, json=body, headers=CHANGE, timeout=20))

        first = threading.Thread(target=ask)
        first.start()
        assert going.wait(10)
        second = threading.Thread(target=ask)  # Waits for the first one's lock.
        second.start()
        time.sleep(0.2)
        rig.server.stop()
        page_server = rig.started[0]
        page_server.should_exit = True
        time.sleep(0.6)  # Longer than a stuck request gets.
        assert first.is_alive()
        go_on.set()
        first.join(10)
        second.join(10)
    assert sorted(reply.status_code for reply in replies) == [200, 503]
    assert moved == ["done"]


def test_a_second_signal_during_the_first_one_blocks_nothing(rig):
    """Under `uv run`, t3rig can get SIGTERM twice. The second can come while the first one's
    handler holds the event's lock."""

    class Interrupted(threading.Event):
        def set(self):
            with self._cond:
                rig.server.stop()
            super().set()

    rig.scheduler.stopping = Interrupted()
    first = threading.Thread(target=rig.server.stop, daemon=True)
    first.start()
    first.join(5)
    assert not first.is_alive() and rig.scheduler.stopping.is_set()


def test_a_slow_stop_says_what_it_waits_for_and_ends(rig, monkeypatch):
    monkeypatch.setattr(serving, "SLOW_SECONDS", 0.2)
    monkeypatch.setattr(serving, "LAST_SECONDS", 0.6)
    said, ended = [], []
    rig.server.print = said.append
    monkeypatch.setattr(serving.os, "_exit", ended.append)
    rig.server.stop()
    with rig.server.at_work("a poll"):
        serving.see_to_stop(rig.server, threading.Event())
    assert ended == [143]
    assert [x for x in said if "a poll" in x] == said and len(said) == 2


def test_a_name_for_every_address_is_never_served(monkeypatch):
    found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("0.0.0.0", 0))]
    monkeypatch.setattr(serving.socket, "getaddrinfo", lambda *_, **__: found)
    with pytest.raises(OSError, match="every address"):
        serving.addresses("everything.invalid", 0)


def test_removing_a_device_ends_its_open_stream_at_once(rig, monkeypatch):
    with served(rig, monkeypatch) as port:
        away = f"http://127.0.0.2:{port}"
        until(lambda: answers(away) == 401)
        with httpx2.Client(base_url=away, headers=CHANGE, timeout=20) as client:
            assert enter(client, new_code(rig.state)).status_code == 204
            with client.stream("GET", "/api/stream") as stream:
                lines = stream.iter_lines()
                assert next(lines).startswith("event: ")
                remove = f"http://127.0.0.1:{port}/api/devices/remove"
                began = time.monotonic()
                assert httpx2.post(remove, json={"id": 1}, headers=CHANGE).status_code == 200
                assert all("keepalive" not in line for line in lines)  # Reads to its end.
                assert time.monotonic() - began < 5  # The next keepalive takes up to 15.
            assert client.get("/api/stream").status_code == 401


def test_an_open_stream_counts_as_use(rig, monkeypatch):
    with served(rig, monkeypatch) as port:
        away = f"http://127.0.0.2:{port}"
        until(lambda: answers(away) == 401)
        with httpx2.Client(base_url=away, headers=CHANGE, timeout=20) as client:
            assert enter(client, new_code(rig.state)).status_code == 204
            with client.stream("GET", "/api/stream") as stream:
                lines = stream.iter_lines()  # Kept, or the client closes the stream.
                assert next(lines).startswith("event: ")
                for days in (60, 120):  # Without another request in between.
                    rig.later = days * 86400
                    rig.server.announce()
                    wanted = time.time() + rig.later - 60
                    until(lambda wanted=wanted: rig.server.devices.known[1]["used"] > wanted)
            assert client.get("/").status_code == 200


def test_a_stream_ends_after_a_day_so_the_cookie_is_renewed(rig, monkeypatch):
    client = rig.paired()
    monkeypatch.setattr(app, "STREAM_SECONDS", -1)
    answer = client.get("/api/stream")  # Would never return.
    assert answer.status_code == 200 and "set-cookie" in answer.headers


def test_code_and_token_are_in_no_file_log_page_or_error(rig, monkeypatch, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    with served(rig, monkeypatch) as port:
        away = f"http://127.0.0.2:{port}"
        until(lambda: answers(away) == 401)
        shown = []
        with httpx2.Client(base_url=away, headers=CHANGE) as client:
            code = new_code(rig.state)
            shown.append(client.post("/api/pair", content=f'{{"code": ["{code}"]}}').text)
            shown.append(enter(client, code).text)
            (token,) = client.cookies.values()
            unused = new_code(rig.state)
            shown += [enter(client, f"{unused}X").text, client.get("/api/devices/remove").text]
            shown.append(client.post("/api/devices/remove", json={"id": token[:5]}).text)
            for path in ("/", "/board", "/needs", "/settings", "/cards/1", "/api/board"):
                shown.append(client.get(path).text)
            monkeypatch.setattr(rig.server.devices, "listed", lambda: 1 / 0)
            assert client.get("/settings").status_code == 500  # With its error in the log.
    output = capfd.readouterr()
    ours = [x for x in caplog.records if not x.name.startswith("http")]  # Not the test's client.
    logged = "\n".join(x.getMessage() for x in ours) + output.out + output.err
    assert "ZeroDivisionError" in logged
    kept = [path for path in rig.state.parent.rglob("*") if path.is_file()]
    assert rig.state.with_suffix(".db") in kept
    everywhere = [*(x.encode() for x in (*shown, logged)), *(path.read_bytes() for path in kept)]
    for secret in (code, unused, code.replace("-", ""), unused.replace("-", ""), token):
        assert not [x for x in everywhere if secret.encode() in x]
    assert rig.state.with_suffix(".db").stat().st_mode & 0o77 == 0


# `t3rig pair`.


@pytest.fixture
def command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    def run():
        code = cli.main(["pair", str(EXAMPLE)])
        said = capsys.readouterr()
        return code, said.out + said.err

    return run, state_file(load_project(EXAMPLE))


def test_pair_makes_a_code_only_if_it_can_be_used(command):
    run, path = command
    code, said = run()
    assert code == 1 and "isn't running" in said
    address = f"http://{AWAY}:8765/"
    with single_runner(path):
        about = {"pid": running(path), "address": address, "there": True}
        code, said = run()
        assert code == 1 and "without a network address" in said
        save_state(page_file(path), about | {"pid": 1})  # From an earlier run.
        assert run()[0] == 1 and not path.with_suffix(".db").exists()
        save_state(page_file(path), about)
        code, said = run()
        assert code == 0 and address in said and "isn't there yet" not in said
        shown = re.search(r"\w{5}-\w{5}", said)[0]
        assert Devices(path).pair(shown, "x")
        save_state(page_file(path), about | {"there": False})
        assert "isn't there yet" in run()[1]
    assert run()[0] == 1  # t3rig has stopped.


def test_a_wildcard_stops_the_start(rig):
    with pytest.raises(TaskError, match="one address"):
        serve(rig.scheduler, 60, "0", 0)
