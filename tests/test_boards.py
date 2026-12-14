from unittest.mock import Mock

import pytest

from t3rig.boards import ADAPTERS, BoardConfig, GitHubProject
from t3rig.task_spec import STATES
from t3rig.tracker import TrackerError


def adapter(monkeypatch, kind, *responses, project=None):
    call = Mock(side_effect=responses)
    monkeypatch.setattr("t3rig.boards._run_json", call)
    return ADAPTERS[kind](BoardConfig(kind, "owner/app", STATES, project)), call


def test_gitlab_labels_notes_and_pagination(monkeypatch):
    row = {
        "iid": 5,
        "title": "Title",
        "description": "body",
        "web_url": "url",
        "labels": ["rig-queue", "task::implement"],
    }
    board, call = adapter(
        monkeypatch, "gitlab", [row], [{"system": True}] * 100, [{"body": "question"}], {}, {}
    )
    (card,) = board.cards()
    assert card.state == "ready" and card.body == "body"
    assert board.comments(5) == ["question"]
    board.comment(5, "reply")
    board.move(card, "running")
    assert "projects/owner%2Fapp/issues?state=opened" in call.call_args_list[0].args[0][2]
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
    assert board.comments(5) == ["test"]
    board.comment(5, "reply")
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
