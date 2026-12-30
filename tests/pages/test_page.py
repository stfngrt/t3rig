import asyncio
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from t3rig.pages.app import create_app
from t3rig.pages.page import FRAGMENTS, BoardServer
from t3rig.pages.serving import listen, network_host
from t3rig.pages.snapshot import snapshot, summary
from t3rig.store.state import single_runner
from t3rig.t3.threads import TaskError
from tests.work.test_scheduler import reply, runner, speccing  # noqa: F401


def card(scheduler, state):
    columns = {c["state"]: c["cards"] for c in snapshot(scheduler)["columns"]}
    (only,) = columns[state]
    return only


def steps(scheduler, state):
    return [(s["task"], s["result"]) for s in card(scheduler, state)["steps"]]


def test_a_card_shows_the_steps_it_has_been_through(runner):  # noqa: F811
    runner.cards = runner.board.rows
    assert steps(runner, "ready") == [("implement", "next"), ("review", "next")]
    runner.tick()
    assert steps(runner, "running") == [("implement", "current"), ("review", "next")]
    assert card(runner, "running")["steps"][0]["link"].startswith("http://t3/")
    reply(runner, "T3RIG DONE")
    runner.tick()
    reply(runner, "T3RIG CHANGES")
    assert steps(runner, "running") == [
        ("implement", "done"),
        ("review", "changes"),
        ("implement", "next"),
        ("review", "next"),
    ]
    runner.tick()
    reply(runner, "Which colour?\nT3RIG BLOCKED")
    assert "Which colour?" in card(runner, "blocked")["reason"]
    # Answered and queued again: a new attempt starts with a clean slate.
    runner.board.rows["1"] = replace(runner.board.rows["1"], state="ready")
    runner.tick()
    assert steps(runner, "running") == [("implement", "current"), ("review", "next")]


def test_a_card_waiting_for_a_person_is_flagged(runner):  # noqa: F811
    runner.tick()
    runner.t3.threads[0]["pendingRequestCount"] = 1
    runner.tick()
    assert card(runner, "running")["needs_input"]
    assert summary(snapshot(runner)) == ["1 card needs you", "1 in progress", "Nothing ready"]


def test_page_escapes_and_serves_only_known_hosts(runner):  # noqa: F811
    row = runner.board.rows["1"]
    runner.board.rows["1"] = replace(row, title="<script>x</script>")
    server = BoardServer(runner, 30)
    server.step()
    client = TestClient(create_app(server), base_url="http://127.0.0.1")
    page = client.get("/board").text
    assert "In progress" in page and "&lt;script&gt;" in page and "<script>x" not in page
    assert client.get("/api/board").json()["checked"]
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400


def test_a_failing_poll_is_shown_and_cleared(runner):  # noqa: F811
    server = BoardServer(runner, 30)
    cards = runner.board.cards

    def broken():
        raise ValueError("odd reply")

    runner.board.cards = broken
    server.step()
    server.step()
    assert "odd reply" in server.fragment("summary")
    assert len(server.events) == 1  # The same failure is logged once.
    runner.board.cards = cards
    server.step()
    assert "odd reply" not in server.fragment("summary")


def test_the_activity_is_in_the_computers_time_zone(runner, monkeypatch):  # noqa: F811
    server = BoardServer(runner, 30)
    server.events.append({"time": "2026-12-29T23:16:05+00:00", "text": "Late"})
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", "Asia/Kolkata")
            time.tzset()
            assert ">04:46:05</time> Late" in server.fragment("log")
    finally:
        time.tzset()


def test_stream_sends_what_changed(runner):  # noqa: F811
    # Before the first poll the board looks empty, and an open page mustn't drop its cards for that.
    early = [name for name in FRAGMENTS if name != "needs"]

    async def collect():
        server = BoardServer(runner, 30)

        async def connected():
            return False

        stream = server.stream(connected, "1")
        first = [await anext(stream) for _ in early]
        assert not server.has_board()
        await asyncio.to_thread(server.step)
        await server.notify()
        later = ""
        for _ in range(20):
            if "event: needs" not in later:
                later += await anext(stream)
        await stream.aclose()
        return first, later

    first, later = asyncio.run(collect())
    assert [m.splitlines()[0] for m in first] == [f"event: {name}" for name in early]
    assert "1 in progress" in later and "event: needs" in later and "event: card" in later


def test_the_address_is_checked_before_any_work():
    for wildcard in ("0.0.0.0", "0", "0x0", "::", "::ffff:0.0.0.0", ""):
        with pytest.raises(TaskError, match="one address"):
            network_host(wildcard)
    with listen(0) as taken, pytest.raises(TaskError, match="try --port"):
        listen(taken.getsockname()[1])


def test_the_network_address_is_as_a_browser_writes_it():
    for same in ("127.0.0.1", "127.1", "localhost", "LocalHost"):
        assert network_host(same) is None
    assert network_host("192.0.2.10") == "192.0.2.10"
    assert network_host("2001:DB8:0::1") == "2001:db8::1"
    assert network_host("::1") == "::1"
    assert network_host("Rig.local") == "rig.local"


def test_one_runner_per_project(tmp_path):
    with single_runner(tmp_path / "s.json"), pytest.raises(TaskError, match="already running"):
        with single_runner(tmp_path / "s.json"):
            pass


def test_a_finished_spec_asks_for_approval(speccing):  # noqa: F811
    speccing.tick()
    reply(speccing, "spec\nT3RIG DONE")
    speccing.tick()
    reply(speccing, "clear\nT3RIG DONE")
    shown = card(speccing, "blocked")
    assert shown["to_approve"] and not shown["reason"]
    server = BoardServer(speccing, 30)
    assert "approve it" in server.page("needs") and ">1<" in server.fragment("badge")


def test_cards_in_no_column_are_shown(runner):  # noqa: F811
    runner.board.rows["1"] = replace(runner.board.rows["1"], state=None)
    runner.tick()
    assert steps(runner, "") == [("implement", "next"), ("review", "next")]
