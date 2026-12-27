from unittest.mock import Mock

import pytest

from t3rig.boards import (
    ADAPTERS,
    BoardConfig,
    Card,
    GitHubProject,
    TrackerError,
    without_quick_actions,
)
from t3rig.project import STATES


def adapter(monkeypatch, kind, *responses, project=None):
    call = Mock(side_effect=responses)
    monkeypatch.setattr("t3rig.boards.run_json", call)
    return ADAPTERS[kind](BoardConfig(kind, "owner/app", STATES, project)), call


def test_gitlab_labels_notes_and_pagination(monkeypatch):
    row = {
        "iid": 5,
        "title": "Title",
        "description": "body",
        "web_url": "url",
        "labels": ["rig-queue", "task::implement"],
    }
    notes = [{"body": "question"}, {"body": "secret", "internal": True}]
    system = [{"system": True, "body": ""}] * 100
    board, call = adapter(monkeypatch, "gitlab", [row], system, notes, {}, {})
    (card,) = board.cards()
    assert card.id == "5" and card.ref == "#5"
    assert card.state == "ready" and card.body == "body"
    assert board.comments("5") == ["question"]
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
    board, call = adapter(
        monkeypatch, "github", [row, {"pull_request": {}}], [{"body": "test"}], {}, ""
    )
    (card,) = board.cards()
    assert card.state == "ready" and not card.body
    assert board.comments("5") == ["test"]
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
    notes = [{"id": 3, "body": "rename it"}, {"id": 4, "body": "", "system": True}]
    board, call = adapter(monkeypatch, "gitlab", [{"iid": 7}], found, notes, [], {})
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
