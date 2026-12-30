from unittest.mock import Mock

import pytest

from t3rig.config.project import STATES
from t3rig.services import TRACKERS
from t3rig.services.boards import (
    BoardConfig,
    Card,
    Comment,
    Missing,
    TrackerError,
    by_person,
)
from t3rig.services.forge import run_json
from t3rig.services.github import GitHubProject
from t3rig.services.gitlab import without_quick_actions


def adapter(monkeypatch, kind, *responses, project=None):
    call = Mock(side_effect=responses)
    monkeypatch.setattr("t3rig.services.forge.run_json", call)
    return TRACKERS[kind].connect(BoardConfig(kind, "owner/app", STATES, project)), call


def test_gitlab_labels_notes_and_pagination(monkeypatch):
    row = {
        "iid": 5,
        "title": "Title",
        "description": "body",
        "web_url": "url",
        "labels": ["rig-queue", "task::implement"],
    }
    notes = [
        {"id": 1, "body": "question", "author": {"id": 1}},
        {"id": 2, "body": "secret", "internal": True, "author": {"id": 1}},
    ]
    system = [{"system": True, "body": ""}] * 100
    board, call = adapter(monkeypatch, "gitlab", [row], system, notes, {}, {})
    board.trusted = lambda: {1}  # The request for it: see test_code_host.py.
    (card,) = board.cards()
    assert card.id == "5" and card.ref == "#5"
    assert card.state == "ready" and card.body == "body"
    assert board.comments("5") == [(1, "question")]
    board.comment("5", "reply")
    board.move(card, "running")
    assert (
        "projects/owner%2Fapp/issues?state=opened&order_by=relative_position&sort=asc"
        in call.call_args_list[0].args[0][2]
    )
    assert "page=2" in call.call_args_list[2].args[0][2]
    assert "body=reply" in call.call_args_list[3].args[0]
    assert call.call_args.args[0][-4:] == [
        "-f",
        "add_labels=in-progress",
        "-f",
        "remove_labels=rig-queue",
    ]


def test_github_labels_exclude_pr(monkeypatch):
    row = {
        "number": 5,
        "title": "Title",
        "body": None,
        "html_url": "url",
        "labels": [{"name": "rig-queue"}],
    }
    comment = {"id": 8, "body": "test", "user": {"id": 1}}
    board, call = adapter(monkeypatch, "github", [row, {"pull_request": {}}], [comment], {}, "")
    board.trusted = lambda: {1}
    (card,) = board.cards()
    assert card.state == "ready" and not card.body
    assert board.comments("5") == [(8, "test")]
    board.comment("5", "reply")
    board.move(card, "running")
    assert "repos/owner/app/issues/5/comments" in call.call_args_list[2].args[0]
    assert call.call_args.args[0][-4:] == [
        "--add-label",
        "in-progress",
        "--remove-label",
        "rig-queue",
    ]


def test_project_filters_other_repos_and_updates_native_field(monkeypatch):
    row = {
        "number": 1,
        "title": "Title",
        "body": "",
        "url": "url",
        "state": "OPEN",
        "repository": {"nameWithOwner": "owner/app"},
        "labels": {"nodes": [{"name": "task::review"}], "pageInfo": {"hasNextPage": False}},
    }
    item = {
        "id": "card",
        "isArchived": False,
        "content": row,
        "fieldValueByName": {"name": "rig-queue"},
    }
    other = dict(item, content=dict(row, repository={"nameWithOwner": "other/repo"}))
    field = {"id": "status", "options": [{"name": v, "id": k} for k, v in STATES.items()]}

    def page(items, more):
        return {
            "data": {
                "node": {
                    "field": field,
                    "items": {
                        "nodes": items,
                        "pageInfo": {"hasNextPage": more, "endCursor": "next"},
                    },
                }
            }
        }

    board, call = adapter(
        monkeypatch,
        "github",
        page([other], True),
        page([item], False),
        {"data": {"updated": True}},
        project="PVT_1",
    )
    assert isinstance(board, GitHubProject)
    (card,) = board.cards()
    assert card.state == "ready" and card.labels == {"task::review"}
    assert "cursor=next" in call.call_args.args[0]
    board.move(card, "review")
    assert {"field=status", "option=review", "item=card", "id=PVT_1"} <= set(call.call_args.args[0])


def test_inaccessible_project_is_not_an_empty_queue(monkeypatch):
    board, _ = adapter(monkeypatch, "github", {"data": {"node": None}}, project="not-found")
    with pytest.raises(TrackerError):
        board.cards()


def test_card_refs():
    assert Card("APP-7", "", "", "", frozenset(), None).ref == "APP-7"


@pytest.mark.parametrize(
    ("body", "posted"),
    [
        ("done\n/close", "done\n\\/close"),
        ('/label ~"Ready"\nok', '\\/label ~"Ready"\nok'),
        ("a\r/close", "a/close"),
        ("\r/close", "\\/close"),
        ("/APPROVE\r\n", "\\/APPROVE\n"),
        ("/home/dev/x.py:3 and a/b", "/home/dev/x.py:3 and a/b"),
    ],
)
def test_agent_replies_cant_run_gitlab_quick_actions(monkeypatch, body, posted):
    assert without_quick_actions(body) == posted
    board, call = adapter(monkeypatch, "gitlab", {})
    board.comment("5", body)
    assert call.call_args.args[0][-1] == f"body={posted}"


def test_gitlab_setup_creates_only_what_is_missing(monkeypatch):
    names = list(STATES.values())
    labels = [{"id": i, "name": name} for i, name in enumerate(names)]
    boards = [
        {"id": 1, "name": "Development", "lists": []},
        {"id": 2, "name": "t3rig", "lists": [{"label": {"name": n}} for n in names[:4]]},
    ]
    board, call = adapter(monkeypatch, "gitlab", labels, {"id": 9}, boards, {})
    assert board.setup(["task::review"]) == ["label task::review", f"column {names[4]}"]
    path, *_, field = call.call_args.args[0][2:]
    assert path == "projects/owner%2Fapp/boards/2/lists" and field == "label_id=4"


def test_gitlab_setup_from_nothing(monkeypatch):
    made = [{"id": i} for i in range(5)]
    board, _ = adapter(monkeypatch, "gitlab", [], *made, [], {"id": 2, "lists": []}, *[{}] * 5)
    lines = board.setup([])
    assert len(lines) == 11 and "board t3rig" in lines


def test_github_setup(monkeypatch):
    labels = [{"name": name.upper()} for name in STATES.values()]
    board, call = adapter(monkeypatch, "github", labels, {})
    assert board.setup(["task::review"]) == ["label task::review"]
    assert call.call_args.args[0][-1] == "color=737278"


@pytest.mark.parametrize("kind", ["gitlab", "github"])
def test_update_sets_only_what_is_given(monkeypatch, kind):
    card = Card("5", "", "", "", frozenset(), None)
    board, call = adapter(monkeypatch, kind, {}, {})
    board.update(card, add="new", remove="old")
    sent = " ".join(call.call_args.args[0])
    assert "new" in sent and "old" in sent and "body" not in sent and "description" not in sent
    board.update(card, body="spec\n/close")
    sent = " ".join(call.call_args.args[0])
    assert "spec" in sent and "label" not in sent
    assert ("\n\\/close" in sent) == (kind == "gitlab")


def test_gitlab_merge_requests_and_closing(monkeypatch):
    found = {
        "iid": 7,
        "web_url": "mr-url",
        "state": "opened",
        "sha": "abc",
        "detailed_merge_status": "need_rebase",
        "has_conflicts": False,
        "head_pipeline": {"status": "failed"},
    }
    notes = [
        {"id": 3, "body": "rename it", "author": {"id": 1}},
        {"id": 4, "body": "", "system": True},
    ]
    board, call = adapter(monkeypatch, "gitlab", [{"iid": 7}], found, notes, [], {})
    board.trusted = lambda: {1}
    request = board.merge_request("issue-5")
    assert (request.iid, request.url, request.state, request.sha) == (
        "7",
        "mr-url",
        "opened",
        "abc",
    )
    assert request.behind and not request.conflict and request.pipeline == "failed"
    assert "merge_requests?source_branch=issue-5&state=all" in call.call_args_list[0].args[0][2]
    assert board.merge_request_notes("7") == [(3, "rename it")]
    assert board.merge_request("issue-6") is None
    board.close(Card("5", "", "", "", frozenset(), None))
    assert call.call_args.args[0][-2:] == ["-f", "state_event=close"]


def test_gitlab_lists_the_accounts_own_new_comments(monkeypatch):
    def event(i, kind, iid, author=1, **fields):
        note = {"id": 100 + i, "body": f"c{i}", "noteable_type": kind, "noteable_iid": iid}
        return {"id": i, "author_id": author, "note": note | fields}

    events = [
        event(9, "MergeRequest", 7),
        event(8, "MergeRequest", 6),  # Merged, so it isn't listed as open.
        event(7, "Issue", 5, author=2),
        event(6, "Issue", 5, internal=True),
        event(5, "Issue", 5),
        event(4, "Commit", None),
        event(3, "Issue", 5),
    ]
    issues = [{"iid": 5, "web_url": "issue-url"}]
    requests = [{"iid": 7, "web_url": "mr-url", "source_branch": "issue-12"}]
    board, call = adapter(monkeypatch, "gitlab", events, events, {"id": 1}, issues, requests)
    assert board.own_comments(None) == (9, [])
    assert board.own_comments(3) == (
        9,
        [
            Comment(105, "5", "issue-url#note_105", "c5"),
            Comment(109, "12", "mr-url#note_109", "c9", True),
        ],
    )
    assert "events?action=commented" in call.call_args_list[0].args[0][2]
    assert "merge_requests?state=opened&iids[]=6&iids[]=7" in call.call_args.args[0][2]


def test_github_lists_the_accounts_own_new_comments(monkeypatch):
    def row(i, author=1, kind="issues"):
        url = f"https://github.com/owner/app/{kind}/5#issuecomment-{i}"
        issue = "https://api.github.com/repos/owner/app/issues/5"
        return {"id": i, "user": {"id": author}, "html_url": url, "issue_url": issue, "body": "c"}

    rows = [row(9), row(8, author=2), row(7, kind="pull"), row(6)]
    board, _ = adapter(monkeypatch, "github", rows, rows, {"id": 1})
    assert board.own_comments(None) == (9, [])
    newest, (comment,) = board.own_comments(6)
    assert newest == 9 and comment == Comment(9, "5", rows[0]["html_url"], "c")


@pytest.mark.parametrize(
    ("body", "person"),
    [
        ("Rename it", True),
        ("The 🤖 got it wrong", True),
        ("🤖 Claude\n\nDone", False),
        ("Done\n\n_🤖 Claude_\n", False),
        ("t3rig: Live.", False),
        ("t3rig · review · round 1\n\nFine", False),
        ("t3rig is slow", True),
        ("> 🤖 Claude, the project's lead\n>\n> Which colour?\n\nBlue, please.", True),
        ("Blue, please.\n\n> Which colour?\n>\n> _🤖 Claude_", True),
        ("> Rename it\n\nDone\n\n🤖 Claude", False),
    ],
)
def test_who_wrote_a_comment(body, person):
    assert by_person(body) == person


@pytest.mark.parametrize("said", ["404 Not found (HTTP 404)", "deleted (HTTP 410)", "(HTTP 502)"])
def test_what_isnt_there_is_told_from_other_failures(tmp_path, said):
    program = tmp_path / "gh"
    program.write_text(f"#!/bin/sh\necho 'gh: {said}' >&2\nexit 1\n")
    program.chmod(0o755)
    with pytest.raises(TrackerError) as error:
        run_json([str(program), "api", "user"])
    assert isinstance(error.value, Missing) == ("HTTP 4" in said) and said in str(error.value)


@pytest.mark.parametrize("program", ["glab", "gh"])
def test_a_call_that_hangs_fails(monkeypatch, tmp_path, program):
    (tmp_path / program).write_text("#!/bin/sh\nexec sleep 20\n")
    (tmp_path / program).chmod(0o755)
    monkeypatch.setattr("t3rig.services.forge.TIMEOUT_SECONDS", 0.2)
    with pytest.raises(TrackerError, match="timed out"):
        run_json([str(tmp_path / program), "api", "user"])
