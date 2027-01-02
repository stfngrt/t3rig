"""The page with the merge requests and their real state. GitLab and GitHub are stand-ins, which
answer with what their GraphQL gives; git is real, with a local remote."""

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from t3rig.config.project import GoLive
from t3rig.pages.app import create_app
from t3rig.pages.merges import look_up, view
from t3rig.pages.page import BoardServer
from t3rig.pages.paper import gather
from t3rig.pages.snapshot import snapshot, summary
from t3rig.services import CODE_HOSTS
from t3rig.services.boards import BoardConfig, MergeRequest, TrackerError
from t3rig.work.pause import pause, resume
from tests.work.test_merge_requests import build, merge, replace_scheduler, reply, rig, worktree  # noqa: F401

URL = "https://gitlab.example/mr/1"  # Of card 1's merge request, as `build` opens it.
GITLAB = {
    "iid": "1",
    "title": "Card one",
    "webUrl": URL,
    "state": "opened",
    "createdAt": "2026-12-01T10:00:00Z",
    "mergedAt": None,
    "closedAt": None,
    "diffHeadSha": "abc",
    "conflicts": False,
    "detailedMergeStatus": "MERGEABLE",
    "mergeableDiscussionsState": True,
    "sourceBranch": "issue-1",
    "sourceProject": {"id": 5},
    "targetProject": {"id": 5},
    "headPipeline": {"status": "SUCCESS"},
}
GITHUB = {
    "number": 1,
    "title": "Card one",
    "url": URL,
    "state": "OPEN",
    "createdAt": "2026-12-01T10:00:00Z",
    "mergedAt": None,
    "closedAt": None,
    "headRefName": "issue-1",
    "headRefOid": "abc",
    "isCrossRepository": False,
    "mergeable": "MERGEABLE",
    "mergeStateStatus": "CLEAN",
    "isDraft": False,
    "reviewDecision": None,
    "baseRef": {"branchProtectionRule": None, "rules": {"nodes": [{"parameters": None}]}},
    "reviewThreads": {"nodes": []},
    "commits": {"nodes": []},
}
RESOLVE = {
    "branchProtectionRule": None,
    "rules": {
        "nodes": [{"parameters": {}}, {"parameters": {"requiredReviewThreadResolution": True}}]
    },
}
CLASSIC = {"branchProtectionRule": {"requiresConversationResolution": True}, "rules": {"nodes": []}}
OPEN_THREAD = {"nodes": [{"isResolved": True}, {"isResolved": False}]}


def checks(*results, more=False):
    nodes = [{"status": "COMPLETED" if r else "QUEUED", "conclusion": r} for r in results]
    contexts = {"nodes": nodes, "pageInfo": {"hasNextPage": more}}
    return {"nodes": [{"commit": {"statusCheckRollup": {"contexts": contexts}}}]}


BLOCKED = {"mergeStateStatus": "BLOCKED"}


class Host:
    """Answers `glab` and `gh` with these rows, and counts the requests."""

    def __init__(self, monkeypatch, kind, *opened, merged=(), closed=(), missing=0, size=50):
        self.opened, self.missing, self.size = list(opened), missing, size
        self.merged, self.closed = merged, closed
        self.kind, self.calls = kind, []
        self.config = BoardConfig(kind, "owner/code", {})
        self.adapter = CODE_HOSTS[kind].connect(self.config)
        monkeypatch.setattr("t3rig.services.forge.run_json", self.run)

    def run(self, command, **_):
        self.calls.append(command)
        if command[2] != "graphql":
            assert "with_merge_status_recheck=true" in command[2]
            return []
        fields = dict(x.split("=", 1) for x in command if "=" in x)
        if "compare(" in fields["query"]:
            names = [f"c{i}" for i in range(fields["query"].count("compare("))]
            behind = {name: {"behindBy": self.missing} for name in names}
            return {"data": {"repository": {"defaultBranchRef": behind}}}
        start = int(fields.get("cursor", 0))
        end = start + self.size
        page = {"hasNextPage": end < len(self.opened), "endCursor": str(end)}
        found = {"open": {"nodes": self.opened[start:end], "pageInfo": page}}
        found["merged"] = {"nodes": list(self.merged)}
        found["closed"] = {"nodes": list(self.closed)}
        return {"data": {"project" if self.kind == "gitlab" else "repository": found}}


def shown(rig):  # noqa: F811
    """What the page says after a look at the code host, by title."""
    server = BoardServer(rig, 30)
    server.look_up()
    found = server.shown()[0]["merge_requests"]
    return {row["title"]: row for row in found["open"] + found["merged"]}


@pytest.fixture
def approve(rig):  # noqa: F811
    """A card that waits in Approve."""
    build(rig)
    assert rig.board.rows["1"].state == "approve"
    return rig


ANSWERS = [
    ("gitlab", {}, 0, "Ready for you", "Its checks passed: merge it to approve"),
    ("gitlab", {"headPipeline": None}, 0, "Ready for you", "It has no checks: merge it"),
    (
        "gitlab",
        {"detailedMergeStatus": "CI_STILL_RUNNING", "headPipeline": {"status": "PENDING"}},
        0,
        "Tests running",
        "Wait",
    ),
    (
        "gitlab",
        {"detailedMergeStatus": "CI_MUST_PASS", "headPipeline": {"status": "RUNNING"}},
        0,
        "Tests running",
        "Wait",
    ),
    (
        "gitlab",
        {"headPipeline": {"status": "FAILED"}},
        0,
        "Tests failed",
        "back to its builder",
    ),
    ("gitlab", {"detailedMergeStatus": "NEED_REBASE"}, 0, "Out of date", "back to its builder"),
    ("gitlab", {"conflicts": True}, 0, "In conflict", "back to its builder"),
    (
        "gitlab",
        {"detailedMergeStatus": "DISCUSSIONS_NOT_RESOLVED"},
        0,
        "Open comments",
        "Resolve them, or move the card to Ready",
    ),
    (
        "gitlab",
        {"detailedMergeStatus": "DRAFT_STATUS", "mergeableDiscussionsState": False},
        0,
        "Open comments",
        "Resolve them",
    ),
    ("gitlab", {"detailedMergeStatus": "NOT_APPROVED"}, 0, "Refused", "needs an approval"),
    ("gitlab", {"detailedMergeStatus": "DRAFT_STATUS"}, 0, "Refused", "still a draft"),
    (
        "gitlab",
        {"detailedMergeStatus": "CI_MUST_PASS", "headPipeline": {"status": "CANCELED"}},
        0,
        "Refused",
        "pipeline has to pass",
    ),
    ("gitlab", {"detailedMergeStatus": "CHECKING"}, 0, "Unknown", "can't tell"),
    ("gitlab", {"detailedMergeStatus": "SOMETHING_NEW"}, 0, "Unknown", "can't tell"),
    ("gitlab", {"headPipeline": {"status": "MANUAL"}}, 0, "Unknown", "can't tell"),
    ("github", {}, 0, "Ready for you", "merge it to approve"),
    ("github", {"commits": checks("SUCCESS", "SKIPPED")}, 0, "Ready for you", "merge it"),
    ("github", {"reviewThreads": OPEN_THREAD}, 0, "Ready for you", "merge it to approve"),
    ("github", BLOCKED | {"commits": checks("SUCCESS", None)}, 0, "Tests running", "Wait"),
    (
        "github",
        BLOCKED | {"commits": checks("FAILURE", None)},
        0,
        "Tests failed",
        "back to its builder",
    ),
    ("github", {"mergeStateStatus": "BEHIND"}, 0, "Out of date", "back to its builder"),
    ("github", BLOCKED, 2, "Out of date", "back to its builder"),
    (
        "github",
        {"mergeStateStatus": "DIRTY", "mergeable": "CONFLICTING"},
        0,
        "In conflict",
        "back to its builder",
    ),
    (
        "github",
        BLOCKED | {"reviewThreads": OPEN_THREAD, "baseRef": RESOLVE},
        0,
        "Open comments",
        "Resolve them, or move the card to Ready",
    ),
    (
        "github",
        BLOCKED | {"reviewThreads": OPEN_THREAD, "baseRef": CLASSIC},
        0,
        "Open comments",
        "Resolve them",
    ),
    ("github", BLOCKED | {"reviewDecision": "REVIEW_REQUIRED"}, 0, "Refused", "review"),
    ("github", {"isDraft": True}, 0, "Refused", "still a draft"),
    ("github", BLOCKED | {"commits": checks("CANCELLED")}, 0, "Refused", "without passing"),
    ("github", BLOCKED, 0, "Refused", "without saying why"),
    (
        "github",
        {"mergeStateStatus": "UNKNOWN", "mergeable": "UNKNOWN"},
        0,
        "Unknown",
        "can't tell",
    ),
    ("github", {"mergeStateStatus": "SOMETHING_NEW"}, 0, "Unknown", "can't tell"),
    ("github", {"commits": checks("SUCCESS", more=True)}, 0, "Unknown", "can't tell"),
]


def test_the_size_is_on_the_card_only_when_the_host_gives_it(approve, monkeypatch):
    for kind, row, fields in (
        (
            "gitlab",
            GITLAB,
            {"diffStatsSummary": {"additions": 148, "deletions": 0, "fileCount": 6}},
        ),
        ("github", GITHUB, {"additions": 148, "deletions": 0, "changedFiles": 6}),
    ):
        for stats in (fields, {}):
            host = Host(monkeypatch, kind, row | stats)
            approve.code = host.adapter
            approve.project = replace(approve.project, code=host.config)
            server = BoardServer(approve, 30)
            server.look_up()
            for html in (server.fragment("board"), server.fragment("panel", "1")):
                assert ("+148" in html and "−0" in html and "6 files" in html) == bool(stats)
                assert "Open merge request" in html


def test_the_state_and_size_are_of_the_merge_request_that_the_card_links_to(approve):
    says(approve, request("2", "issue-1", pipeline="running", size=(148, 12, 6)))
    server = BoardServer(approve, 30)
    server.look_up()
    html = server.fragment("board")
    assert approve.runs["1"]["mr"]["url"] in html
    assert "Tests running" not in html and "+148" not in html

    # Also while it's built again, when the card links to none.
    one = request("1", "issue-1", size=(5, 6, 1))
    says(approve, one, request("2", "issue-1", day=2, size=(148, 12, 6)))
    approve.board.rows["1"] = replace(approve.board.rows["1"], state="ready")
    approve.tick()
    assert approve.board.rows["1"].state == "running"
    server = BoardServer(approve, 30)
    server.look_up()
    for html in (server.fragment("board"), server.fragment("panel", "1")):
        assert "+5<" in html and "+148" not in html
    assert one.url in server.fragment("card", "1")


def test_each_state_is_shown_for_each_hosts_answer(approve, monkeypatch):
    for kind, fields, missing, label, then in ANSWERS:
        row = {"gitlab": GITLAB, "github": GITHUB}[kind] | fields
        host = Host(monkeypatch, kind, row, missing=missing)
        approve.code = host.adapter
        approve.project = replace(approve.project, code=host.config)
        found = shown(approve)["Card one"]
        assert (found["label"], found["ref"]) == (label, "#1"), (kind, fields)
        assert then in found["next"], (kind, fields)
        assert found["yours"] == (label in {"Ready for you", "Open comments", "Refused"})


@pytest.mark.parametrize("kind", ["gitlab", "github"])
def test_the_number_of_requests_doesnt_grow_with_the_merge_requests(monkeypatch, kind):
    row = {"gitlab": GITLAB, "github": GITHUB}[kind]
    waiting = {"gitlab": {"detailedMergeStatus": "UNCHECKED"}, "github": BLOCKED}[kind]
    host = Host(monkeypatch, kind, *[row | waiting] * 40)
    assert len(host.adapter.merge_requests()) == 40 and len(host.calls) == 2
    host = Host(monkeypatch, kind, *[row] * 7, size=3)  # Every page is read.
    assert len(host.adapter.merge_requests()) == 7 and len(host.calls) == 3


@pytest.mark.parametrize("kind", ["gitlab", "github"])
def test_the_ten_merged_and_the_ten_closed_last_are_listed(monkeypatch, kind):
    row = {"gitlab": GITLAB, "github": GITHUB}[kind]
    done = {"state": {"gitlab": "merged", "github": "MERGED"}[kind]}
    rows = [row | done | {"mergedAt": f"2026-12-{day:02}T10:00:00Z"} for day in range(1, 13)]
    found = Host(monkeypatch, kind, merged=rows).adapter.merge_requests()
    assert [r.merged[8:10] for r in found] == [f"{day:02}" for day in range(12, 2, -1)]
    assert {r.state for r in found} == {"merged"}
    state = {"gitlab": "closed", "github": "CLOSED"}[kind]
    rows = [row | {"state": state, "closedAt": r["mergedAt"]} for r in rows]
    found = Host(monkeypatch, kind, closed=rows).adapter.merge_requests()
    assert [r.closed[8:10] for r in found] == [f"{day:02}" for day in range(12, 2, -1)]
    assert {r.state for r in found} == {"closed"}


@pytest.mark.parametrize("kind", ["gitlab", "github"])
def test_an_unreadable_answer_is_an_error(monkeypatch, kind):
    host = Host(monkeypatch, kind)
    monkeypatch.setattr("t3rig.services.forge.run_json", lambda _: {"errors": ["no"], "data": None})
    with pytest.raises(TrackerError):
        host.adapter.merge_requests()


# What the page makes of it. The code host is a list from here on.


def request(iid, branch=None, day=1, **fields):
    url = f"https://gitlab.example/mr/{iid}"
    about = {"title": f"Request {iid}", "opened": f"2026-12-{day:02}T10:00:00Z"}
    about |= {"branch": branch, "mergeable": True}
    return MergeRequest(iid, url, "opened", "abc", **(about | fields))


def done(iid, branch=None, day=1):
    return replace(request(iid, branch), state="merged", merged=f"2026-12-{day:02}T12:00:00Z")


def says(rig, *requests):  # noqa: F811
    rig.board.merge_requests = lambda: list(requests)


def test_one_without_a_card_is_listed_and_promises_no_builder(rig):  # noqa: F811
    says(rig, request("8", "tidy"), request("9", pipeline="failed"))
    found = shown(rig)
    assert found["Request 8"]["label"] == "Ready for you"
    assert found["Request 8"]["next"].endswith("merge it, unless the lead is about to")
    assert found["Request 9"]["label"] == "Tests failed" and not found["Request 9"]["yours"]
    assert found["Request 9"]["next"] == "It has no card, so no builder is on it"


def test_one_from_a_fork_never_gets_the_card(approve, monkeypatch):
    fork = GITHUB | {"isCrossRepository": True, "title": "Fork", "url": "fork"}
    approve.code = Host(monkeypatch, "github", GITHUB, fork).adapter
    found = shown(approve)
    assert found["Fork"]["ref"] == "" and found["Card one"]["ref"] == "#1"


def test_its_never_ready_before_its_card_is_in_approve(rig):  # noqa: F811
    path = worktree(rig)
    says(rig, request("1", "issue-1"), request("2", "issue-2"))
    reply(rig, "Nothing to ask.\nT3RIG DONE")
    rig.tick()
    found = shown(rig)["Request 1"]
    assert found["label"] == "Still being built or reviewed" and not found["yours"]
    assert found["next"] == "Its builder is on it"
    assert path.exists()
    reply(rig, "Built.\nT3RIG DONE")
    rig.tick()
    found = shown(rig)["Request 1"]
    assert rig.board.rows["1"].state == "review"
    assert found["label"] == "Still being built or reviewed"
    assert found["next"] == "Wait: review is at work on it"
    says(rig, request("1", "issue-1", pipeline="failed"), request("2", "issue-2"))
    assert shown(rig)["Request 1"]["label"] == "Tests failed"
    gone = shown(rig)["Request 2"]  # Card 2 isn't on the board.
    assert gone["label"] == "Unknown" and not gone["yours"] and "isn't on the board" in gone["next"]
    reply(rig, "Which one?\nT3RIG BLOCKED")
    found = shown(rig)["Request 1"]
    assert found["yours"] and found["next"] == "It stopped, and its card needs an answer"


def test_those_that_wait_for_the_operator_come_first_each_oldest_first(approve):
    says(
        approve,
        request("5", day=9),
        request("6", day=2, pipeline="running"),
        request("7", day=3),
        request("8", day=1, conflict=True),
        request("1", "issue-1", day=5, comments=True),
    )
    assert list(shown(approve)) == [f"Request {i}" for i in (7, 1, 5, 8, 6)]


def test_the_first_state_that_holds_is_shown(approve):
    worst = {"behind": True, "pipeline": "failed", "comments": True, "refused": "It's a draft"}
    labels = []
    for field, over in (
        ("behind", False),
        ("pipeline", "running"),
        ("comments", False),
        ("refused", ""),
        ("pipeline", None),
    ):
        says(approve, request("1", "issue-1", **worst))
        labels.append(shown(approve)["Request 1"]["label"])
        worst[field] = over
    assert labels == ["Out of date", "Tests failed", "Open comments", "Refused", "Tests running"]


def test_paused_it_goes_back_only_after_resume(approve):
    says(approve, request("1", "issue-1", conflict=True))
    pause(approve.path, "a test")
    assert shown(approve)["Request 1"]["next"].endswith("to its builder after resume")


@pytest.mark.parametrize("reason", [{"pipeline": "failed"}, {"behind": True}, {"conflict": True}])
def test_after_one_fix_it_says_that_the_card_will_need_an_answer(approve, reason):
    broken = replace(approve.board.requests["issue-1"], **reason)
    approve.board.requests["issue-1"] = broken
    says(approve, replace(request("1", "issue-1"), sha=broken.sha, **reason))
    assert shown(approve)["Request 1"]["next"] == "It goes back to its builder at t3rig's next poll"
    approve.tick()
    assert approve.board.rows["1"].state == "running"
    reply(approve, "Fixed.\nT3RIG DONE")
    approve.tick()  # The review starts.
    pause(approve.path, "a test")
    reply(approve, "Fine.\nT3RIG DONE")
    approve.tick()
    assert approve.board.rows["1"].state == "approve"
    assert "will need an answer after resume" in shown(approve)["Request 1"]["next"]
    resume(approve.path)
    assert "will need an answer at t3rig's next poll" in shown(approve)["Request 1"]["next"]
    approve.tick()
    assert approve.board.rows["1"].state == "blocked"


# "Needs you", its number and the paper.


@pytest.mark.parametrize(
    ("fields", "counted", "said"),
    [
        ({}, 1, "Ready for you"),
        ({"pipeline": "running"}, 0, "Tests running"),
        ({"comments": True}, 1, "Open comments"),
        ({"mergeable": False}, 1, "Unknown"),
    ],
)
def test_needs_you_has_the_same_state_and_counts_what_waits_for_the_operator(
    approve, fields, counted, said
):
    says(approve, request("1", "issue-1", **fields))
    server = BoardServer(approve, 30)
    server.look_up()
    needs = server.fragment("needs")
    assert said in needs and URL in needs and ('class="waits"' in needs) == (not counted)
    assert ("badge" in server.fragment("badge")) == bool(counted)
    assert ("1 card needs you" in server.fragment("summary")) == bool(counted)
    assert ("needs-you" in server.fragment("board")) == bool(counted)
    approve.t3.threads.clear()
    facts = gather(approve, datetime.now().astimezone(), server.listing)
    assert facts["figures"][3][0] == len(facts["needs"]) == counted


def test_needs_you_before_the_host_has_answered_and_after_a_close(approve):
    assert "Unknown" in BoardServer(approve, 30).fragment("needs")
    says(approve)
    approve.board.requests["issue-1"] = replace(approve.board.requests["issue-1"], state="closed")
    approve.tick()
    server = BoardServer(approve, 30)
    server.look_up()
    assert "closed without merging" in server.fragment("needs")


# The merged ones.


@pytest.fixture
def lives(rig):  # noqa: F811
    rig.project = replace(rig.project, go_live=GoLive("test ! -e ../broken", None))
    return rig


def label(rig, iid="1"):  # noqa: F811
    return shown(rig)[f"Request {iid}"]["label"]


def test_a_merged_one_is_going_live_and_then_running_also_after_a_restart(lives):
    build(lives)
    says(lives, request("1", "issue-1"), done("7", "tidy"), done("8", "issue-8"))
    server, seen = BoardServer(lives, 30), []
    server.look_up()
    server.announce = lambda: seen.append(server.page("merges", found=server.ended_requests()))
    merge(lives)
    lives.tick()
    assert "Going live." in seen[0] and "Ready for you" not in seen[0]  # During the poll.
    assert ">Running<" in server.page("merges", found=server.ended_requests())
    says(lives, done("1", "issue-1", 5), done("7", "tidy", 4), done("8", "issue-8", 3))
    for each in (lives, replace_scheduler(lives)):
        found = shown(each)
        assert list(found) == ["Request 1", "Request 7", "Request 8"]
        assert [row["label"] for row in found.values()] == ["Running", "Unknown", "Unknown"]
        assert "It had no card" in found["Request 7"]["next"]
        assert "no record" in found["Request 8"]["next"]


def test_a_failed_one_says_so_also_after_a_restart(lives):
    build(lives)
    (lives.main.parent / "broken").write_text("")
    merge(lives)
    lives.tick()
    says(lives, done("1", "issue-1"))
    assert label(lives) == label(replace_scheduler(lives)) == "Going live failed"
    lives.board.rows["1"] = replace(lives.board.rows["1"], state="ready")
    (lives.main.parent / "broken").unlink()
    lives.tick()
    assert label(lives) == "Running"


def test_one_merged_before_its_review_ended_isnt_live_yet(lives):
    worktree(lives)
    lives.tick()
    says(lives, done("1", "issue-1"))
    found = shown(lives)["Request 1"]
    assert found["label"] == "Not live yet" and "once its card is finished" in found["next"]


def test_without_go_live_it_only_says_merged(approve):
    merge(approve)
    approve.tick()
    says(approve, done("1", "issue-1"), done("7"))
    assert label(approve) == label(approve, "7") == "Merged"


def test_a_merge_that_no_poll_has_seen_yet_needs_nothing(approve):
    says(approve, done("1", "issue-1"))
    server = BoardServer(approve, 30)
    server.look_up()
    assert "Nothing needs you" in server.fragment("needs")


# When the code host fails, and the page itself.


def test_a_failure_keeps_the_last_state_with_its_age_and_the_polls_go_on(approve):
    says(approve, request("1", "issue-1"))
    server = BoardServer(approve, 30)
    server.look_up()
    old = (datetime.now(UTC) - timedelta(minutes=12)).isoformat()
    server.listing = replace(server.listing, at=old)

    def fails():
        raise TrackerError("offline")

    approve.board.merge_requests = fails
    server.look_up()
    server.look_up()
    page = server.fragment("merges")
    assert "Ready for you" in page and "offline" in page and "12 min ago" in page
    assert "12 min ago" in server.fragment("needs")
    assert len([e for e in server.events if "offline" in e["text"]]) == 1
    server.step()
    assert not server.error and not approve.failing
    says(approve, request("1", "issue-1"))
    server.look_up()
    assert "offline" not in server.fragment("merges")


def test_a_first_look_that_fails_has_no_age(approve):
    def fails():
        raise TrackerError("offline")

    approve.board.merge_requests = fails
    server = BoardServer(approve, 30)
    server.look_up()
    needs, page = server.fragment("needs"), server.fragment("merges")
    assert "Can't reach GitLab.</p>" in needs and "Unknown" in needs
    assert "offline" in page and "never" not in needs + page


def test_the_page_is_served_escaped_and_looks_by_itself(approve):
    says(approve, request("1", "issue-1", title="<script>x</script>"))
    server = BoardServer(approve, 30)
    with TestClient(create_app(server), base_url="http://127.0.0.1") as client:
        deadline = time.monotonic() + 10
        while not (found := client.get("/api/board").json()["merge_requests"])["open"]:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        page = client.get("/merge-requests").text
    assert found["open"][0]["state"] == "ready" and found["error"] == ""
    assert "&lt;script&gt;x" in page and "<script>x" not in page and 'aria-current="page"' in page
    assert 'href="/merge-requests"' in page and 'sse-swap="merges"' in page


def test_without_merge_requests_nothing_is_offered_or_asked(rig):  # noqa: F811
    rig.project = replace(rig.project, merge_requests=False)
    server = BoardServer(rig, 30)
    server.look_up = lambda: pytest.fail("the code host was asked")
    with TestClient(create_app(server), base_url="http://127.0.0.1") as client:
        assert client.get("/merge-requests").status_code == 404
        assert "erge requests" not in client.get("/board").text
        assert "merge_requests" not in client.get("/api/board").json()


def test_the_view_leaves_the_board_as_it_was(approve):
    says(approve, request("1", "issue-1"))
    board = snapshot(approve)
    before = repr(board)
    view(approve, board, look_up(approve))
    assert repr(board) == before and summary(board)[0] == "1 card needs you"
