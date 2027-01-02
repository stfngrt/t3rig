"""GitLab: issues on a board, and merge requests. Reached through `glab`."""

import re
from functools import partial
from typing import Any
from urllib.parse import quote

from t3rig.services import forge
from t3rig.services.boards import (
    BoardConfig,
    Card,
    Comment,
    MergeRequest,
    Service,
    same_text,
)

BOARD_NAME = "t3rig"
PLANNER = 15  # GitLab's access level from which a member's comments reach agents.
# What GitLab's pipelines are in until they end.
UNDERWAY = {
    *("created", "waiting_for_resource", "preparing", "waiting_for_callback", "pending"),
    *("running", "canceling"),
}
REFUSED = {  # Why GitLab doesn't allow a merge, for a person. Reasons with a field aren't here.
    "DRAFT_STATUS": "It's still a draft",
    "NOT_APPROVED": "It still needs an approval",
    "REQUESTED_CHANGES": "A reviewer asked for changes",
    "BLOCKED_STATUS": "Another merge request has to be merged first",
    "CI_MUST_PASS": "Its pipeline has to pass first",
    "EXTERNAL_STATUS_CHECKS": "An external check hasn't passed",
    "JIRA_ASSOCIATION": "It has to name a Jira issue",
    "MISSING_LINKED_WORK_ITEM": "It has to link a work item",
    "LOCKED_PATHS": "It changes files that someone locked",
    "LOCKED_LFS_FILES": "It changes files that someone locked",
    "MERGE_TIME": "It may only be merged at a set time",
    "SECURITY_POLICIES_VIOLATIONS": "It breaks a security policy",
    "SECURITY_POLICY_PIPELINE_CHECK": "A security policy's pipeline hasn't passed",
    "TITLE_NOT_MATCHING": "Its title doesn't follow the project's rule",
    "COMMITS_STATUS": "Its branch is gone or has no commits",
}
# The path of an uploaded file: by the project's number, or in older texts by its name.
UPLOAD = re.compile(
    r"(/-/project/[0-9]+|(/\w[\w.-]*){2,})/uploads/[0-9a-f]{32}/"
    r"(?!\.+$)([\w.+-]|%[89A-F][0-9A-F])+",  # Escaped letters, but no escaped dot or slash.
    re.ASCII,
)


class GitLab(forge.Forge):
    """A GitLab issue board: each column is a label list, and dragging a card changes its label."""

    def __init__(self, config: BoardConfig):
        super().__init__(config, "glab", f"projects/{quote(config.repo, safe='')}")

    def cards(self) -> list[Card]:
        cards = []
        # The order people drag cards into on the board.
        for row in self.pages("/issues?state=opened&order_by=relative_position&sort=asc"):
            card_id, labels = str(row["iid"]), frozenset(row["labels"])
            body = row.get("description") or ""
            place = self.place(labels)
            cards.append(Card(card_id, row["title"], body, row["web_url"], labels, *place))
        return cards

    def card(self, card_id: str) -> Card:
        return self.read(
            forge.run_json([*self.cli, f"{self.base}/issues/{quote(card_id, safe='')}"])
        )

    def read(self, row: dict[str, Any]) -> Card:
        """An issue as a card, without where it is."""
        body, labels = row.get("description") or "", frozenset(row["labels"])
        return Card(str(row["iid"]), row["title"], body, row["web_url"], labels, None)

    def create(self, title: str, body: str, label: str | None) -> Card:
        body = self.stored(body)
        for card in self.cards():
            if same_text(card.title, title) and same_text(card.body, body):
                return card
        fields = {"title": title, "description": body}
        return self.read(self.post("/issues", **fields, **({"labels": label} if label else {})))

    def commit_url(self, sha: str) -> str:
        return f"https://{self.config.host or SERVICE.host}/{self.config.repo}/-/commit/{sha}"

    def changes_url(self, request_url: str) -> str:
        return f"{request_url}/diffs"

    def merge_request(self, branch: str) -> MergeRequest | None:
        path = f"/merge_requests?source_branch={quote(branch, safe='')}&state=all"
        rows = self.pages(f"{path}&order_by=created_at&sort=desc")
        newest = next((row for row in rows if self.from_here(row)), None)
        if newest is None:
            return None
        path = f"{self.base}/merge_requests/{newest['iid']}?with_merge_status_recheck=true"
        row = forge.run_json([*self.cli, path])
        status = row.get("detailed_merge_status") or ""
        return MergeRequest(
            str(row["iid"]),
            row["web_url"],
            row["state"],
            row.get("sha") or "",
            behind=status == "need_rebase",  # Only where merges must fast-forward.
            conflict=bool(row.get("has_conflicts")) or status == "conflict",
            pipeline=(row.get("head_pipeline") or {}).get("status"),
        )

    def merge_requests(self) -> list[MergeRequest]:
        rows = list(self.listed(GITLAB_REQUESTS, path=self.config.repo))
        if any(row["detailedMergeStatus"] == "UNCHECKED" for row in rows):
            # GitLab checks only when it's asked to. The next poll has the result.
            next(self.pages("/merge_requests?state=opened&with_merge_status_recheck=true"), None)
        return [self.described(row) for row in rows]

    def every_merge_request(self, page: int) -> list[MergeRequest]:
        path = "/merge_requests?state=all&order_by=created_at&sort=desc"
        return [
            MergeRequest(
                str(row["iid"]),
                row["web_url"],
                row["state"],
                row.get("sha") or "",
                title=row["title"],
                branch=row["source_branch"] if self.from_here(row) else None,
                opened=row["created_at"],
                merged=row.get("merged_at") or "",
                closed=row.get("closed_at") or "",
            )
            for row in self.page(path, page)
        ]

    def described(self, row: dict[str, Any]) -> MergeRequest:
        stats = row.get("diffStatsSummary") or {}
        status = row["detailedMergeStatus"]
        pipeline = ((row["headPipeline"] or {}).get("status") or "").lower() or None
        if pipeline in UNDERWAY or status == "CI_STILL_RUNNING":
            pipeline = "running"
        return MergeRequest(
            row["iid"],
            row["webUrl"],
            row["state"],
            row["diffHeadSha"] or "",
            size=(stats["additions"], stats["deletions"], stats["fileCount"])
            if all(stats.get(key) is not None for key in ("additions", "deletions", "fileCount"))
            else None,
            behind=status == "NEED_REBASE",
            conflict=row["conflicts"] or status == "CONFLICT",
            pipeline=pipeline,
            title=row["title"],
            # A deleted fork is empty.
            branch=row["sourceBranch"] if row["sourceProject"] == row["targetProject"] else None,
            opened=row["createdAt"],
            merged=row["mergedAt"] or "",
            closed=row["closedAt"] or "",
            comments=status == "DISCUSSIONS_NOT_RESOLVED" or not row["mergeableDiscussionsState"],
            # That it must pass is no reason of its own while it's running.
            refused=""
            if status == "CI_MUST_PASS" and pipeline == "running"
            else REFUSED.get(status, ""),
            mergeable=status == "MERGEABLE",
        )

    def from_here(self, row: dict[str, Any]) -> bool:
        """Whether a merge request comes from the project itself, not from a fork."""
        return row.get("source_project_id") == row.get("target_project_id")

    def trusted(self) -> set[int]:
        return {
            row["id"]
            for row in self.pages("/members/all")  # Also those of its groups.
            if row["access_level"] >= PLANNER and row.get("state", "active") == "active"
        }

    def notes(self, path: str) -> list[tuple[int, str]]:
        rows = self.from_trusted(self.written(path), "author")
        return [(note["id"], note["body"]) for note in rows]

    def written(self, path: str) -> list[dict[str, Any]]:
        """The public comments there, as GitLab gives them, oldest first. Anyone can have written
        them, so no agent may get them like this."""
        # Internal notes stay out: the agent's reply is posted where everyone can read it.
        return [
            note
            for note in self.pages(f"{path}/notes?order_by=created_at&sort=asc")
            if not (note.get("system") or note.get("internal") or note.get("confidential"))
        ]

    def merge_request_notes(self, iid: str) -> list[tuple[int | str, str]]:
        return self.notes(f"/merge_requests/{iid}")

    def close(self, card: Card) -> None:
        forge.run_json(
            [*self.cli, f"{self.base}/issues/{card.id}", "-X", "PUT", "-f", "state_event=close"]
        )

    def comments(self, card_id: str) -> list[tuple[int, str]]:
        return self.notes(f"/issues/{card_id}")

    def comment_url(self, card: Card, comment_id: int) -> str:
        return f"{card.url}#note_{comment_id}"

    def own_comments(self, after: int | None) -> tuple[int, list[Comment]]:
        # One request covers every card and merge request. An event's id says when GitLab listed
        # it, so unlike the comment's own, a late one can't be passed over.
        newest, notes = after or 0, []
        for event in self.pages("/events?action=commented"):
            if after is None:
                return event["id"], []
            if event["id"] <= after:
                break
            newest = max(newest, event["id"])
            note = event.get("note") or {}
            hidden = note.get("system") or note.get("internal") or note.get("confidential")
            if note and not hidden and self.is_own(event["author_id"]):
                notes.append(note)
        cards = {
            row["iid"]: (str(row["iid"]), row["web_url"])
            for row in self.about(notes, "Issue", "/issues?")
        }
        requests = {
            row["iid"]: (row["source_branch"].removeprefix("issue-"), row["web_url"])
            for row in self.about(notes, "MergeRequest", "/merge_requests?state=opened&")
            if row["source_branch"].startswith("issue-") and self.from_here(row)
        }
        found = []
        for note in reversed(notes):
            merging = note["noteable_type"] == "MergeRequest"
            if place := (requests if merging else cards).get(note["noteable_iid"]):
                url = f"{place[1]}#note_{note['id']}"
                found.append(Comment(note["id"], place[0], url, note["body"], merging))
        return newest, found

    def own_remarks(self, after: Any) -> tuple[Any, list[Comment]]:
        newest, found = self.own_comments(after)
        return newest, [comment for comment in found if comment.merge_request]

    def about(self, notes: list[dict[str, Any]], kind: str, path: str) -> list[dict[str, Any]]:
        """The issues or merge requests these comments are on."""
        iids = sorted({n["noteable_iid"] for n in notes if n["noteable_type"] == kind})
        return list(self.pages(path + "&".join(f"iids[]={i}" for i in iids))) if iids else []

    def stored(self, body: str) -> str:
        return without_quick_actions(body)

    def comment(self, card_id: str, body: str) -> None:
        self.post(f"/issues/{card_id}/notes", body=self.stored(body))

    def update(
        self,
        card: Card,
        body: str | None = None,
        add: str | None = None,
        remove: str | None = None,
    ) -> None:
        fields = {
            "description": None if body is None else without_quick_actions(body),
            "add_labels": add,
            "remove_labels": remove,
        }
        args = [a for k, v in fields.items() if v is not None for a in ("-f", f"{k}={v}")]
        forge.run_json([*self.cli, f"{self.base}/issues/{card.id}", "-X", "PUT", *args])

    def setup(self, selectors: list[str]) -> list[str]:
        made = []
        ids = {row["name"]: row["id"] for row in self.pages("/labels")}
        for name, color in self.wanted_labels(selectors).items():
            if name not in ids:
                ids[name] = self.post("/labels", name=name, color=color)["id"]
                made.append(f"label {name}")
        board = next((b for b in self.pages("/boards") if b["name"] == BOARD_NAME), None)
        if board is None:
            board = self.post("/boards", name=BOARD_NAME)
            made.append(f"board {BOARD_NAME}")
        listed = {(row.get("label") or {}).get("name") for row in board.get("lists") or []}
        for name in self.config.states.values():
            if name not in listed:
                self.post(f"/boards/{board['id']}/lists", label_id=str(ids[name]))
                made.append(f"column {name}")
        return made

    def create_label(self, name: str) -> None:
        if name not in {label.name for label in self.labels()}:
            self.post("/labels", name=name, color=forge.SELECTOR_COLOR)

    def change_label(self, name: str, color: str, description: str) -> None:
        fields = {"color": color, "description": description}
        self.send("PUT", f"/labels/{quote(name, safe='')}", **fields)


GITLAB_REQUESTS = """
query($path:ID!, $cursor:String) {
  project(fullPath:$path) {
    open: mergeRequests(state:opened, first:50, after:$cursor) {
      pageInfo { hasNextPage endCursor }
      nodes { ...facts }
    }
    merged: mergeRequests(state:merged, first:10, sort:MERGED_AT_DESC) { nodes { ...facts } }
    closed: mergeRequests(state:closed, first:10, sort:CLOSED_AT_DESC) { nodes { ...facts } }
  }
}
fragment facts on MergeRequest {
  iid title webUrl state createdAt mergedAt closedAt diffHeadSha conflicts detailedMergeStatus
  mergeableDiscussionsState sourceBranch sourceProject { id } targetProject { id }
  headPipeline { status }
  diffStatsSummary { additions deletions fileCount }
}
"""


def without_quick_actions(body: str) -> str:
    """Escape lines GitLab would run as commands, such as `/close` or `/label ~Ready`. Comments
    and specs hold agents' replies, which mustn't be able to approve, close or relabel work."""
    return re.sub(r"(?m)^/(?=[A-Za-z_]+(?:\s|$))", r"\\/", body.replace("\r", ""))


def problem(config: BoardConfig, where: str) -> str | None:
    if not forge.is_path(config.repo):
        return f"expected {where}.repo like owner/repo"
    return "project_id selects a GitHub Project" if config.project_id else None


SERVICE = Service(
    name="GitLab",
    host="gitlab.com",
    connect=GitLab,
    problem=problem,
    program="glab",
    sign_in=partial(forge.auth_login, "glab"),
    one_list=True,
    is_upload=lambda path: UPLOAD.fullmatch(path) is not None,
)
