"""Issue boards behind one small interface. The tracker owns the board; t3rig reads and moves cards.

To add a tracker, implement `Board` and register it in `ADAPTERS`. Nothing else knows which tracker
is in use. The code and its merge requests can live on another host, behind `Merging`.
"""

import json
import re
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

TIMEOUT_SECONDS = 60
BOARD_NAME = "t3rig"
STATE_COLORS = {
    "ready": "#1f75cb",
    "running": "#c17d10",
    "review": "#7b58cf",
    "blocked": "#dd2b0e",
    "approve": "#2f6f9f",
    "done": "#108548",
}
SELECTOR_COLOR = "#737278"
CODE_HOSTS = ("github", "gitlab")  # The adapters that are `Merging` too.
PLANNER = 15  # GitLab's access level from which a member's comments reach agents.
# What GitHub's check runs and commit statuses end with. The rest, such as "cancelled", is neither.
PASSED = {"success", "skipped", "neutral"}
FAILED = {"failure", "timed_out", "startup_failure", "error"}
HEARD = 500  # How many ids of comments on merge requests that aren't open any more are kept.


class TrackerError(Exception):
    """A tracker command failed or couldn't run."""


@dataclass(frozen=True)
class Card:
    id: str  # The tracker's own id, such as "42". Some trackers use keys like "APP-42".
    title: str
    body: str
    url: str
    labels: frozenset[str]
    state: str | None  # One of `STATES`'s keys, or None when the card is in no mapped column.
    # The names of its columns when it has the labels of several, and then no `state`. Which one was
    # meant is for a person to say, so nothing is done on the card until one is left.
    conflict: tuple[str, ...] = ()

    @property
    def ref(self) -> str:
        return card_ref(self.id)

    @property
    def problem(self) -> str:
        """What's wrong with a card in several columns, and what to do about it."""
        two = len(self.conflict) == 2
        names = f"{', '.join(self.conflict[:-1])} and {self.conflict[-1]}"
        return (
            f"in {'two' if two else len(self.conflict)} columns, {names}: "
            f"remove {'one' if two else 'all but one'} of the labels in the tracker"
        )


def card_ref(card_id: str) -> str:
    """How people write a card's id: `#42`, or a key as it is."""
    return f"#{card_id}" if card_id.isdigit() else card_id


@dataclass(frozen=True)
class Comment:
    """A comment on a card, or on the open merge request from a card's branch."""

    id: int | str  # Text on a GitHub pull request, which has several rows of ids.
    card: str  # The card's id.
    url: str
    body: str
    merge_request: bool = False


def by_person(body: str) -> bool:
    """Whether a person wrote this comment. Agents post from the operator's account too, and sign
    with a line that starts with 🤖, at the top or the bottom. A
    quoted signature doesn't count. t3rig's own comments start with its name."""
    lines = [line.lstrip(" \t*_#-") for line in body.splitlines() if line.strip()] or [""]
    signed = lines[0].startswith("🤖") or lines[-1].startswith("🤖")
    return not signed and not body.lstrip().startswith(("t3rig:", "t3rig ·"))


class Board(Protocol):
    def cards(self) -> list[Card]:
        """Every open card, in the order to take them. A missing card withdraws authorization, so
        raise TrackerError rather than return an incomplete list."""
        ...

    def comments(self, card_id: str) -> list[tuple[int, str]]:
        """A card's comments, oldest first, with their ids. Only from people with access to the
        project, since agents are given them. Raise TrackerError if that can't be found out."""
        ...

    def comment_url(self, card: Card, comment_id: int) -> str:
        """The link to one of a card's comments."""
        ...

    def own_comments(self, after: int | None) -> tuple[int, list[Comment]]:
        """The comments made with the account t3rig is signed in with, oldest first, and where to
        go on next time: pass that as `after`. With None there are no comments, only the place."""
        ...

    def comment(self, card_id: str, body: str) -> None: ...
    def move(self, card: Card, state: str | None) -> None:
        """Put the card in this state's column, or in none."""
        ...

    def update(
        self,
        card: Card,
        body: str | None = None,
        add: str | None = None,
        remove: str | None = None,
    ) -> None:
        """Replace the card's description, or add and remove a label."""
        ...

    def close(self, card: Card) -> None: ...

    def setup(self, selectors: list[str]) -> list[str]:
        """Create what's missing for these selector labels and the columns. Says what it made."""
        ...


@dataclass(frozen=True)
class MergeRequest:
    """The newest merge request from a card's branch, as far as t3rig needs it."""

    iid: str
    url: str
    state: str  # "opened", "merged" or "closed".
    sha: str  # Its newest commit.
    behind: bool = False  # The default branch moved on, so it can't be merged as it is.
    conflict: bool = False
    # Its newest pipeline's status. t3rig acts on "failed" and "success"; any other is neither.
    pipeline: str | None = None


class Merging(Protocol):
    """The host of the code and its merge requests. It can be the board's or another one."""

    def merge_request(self, branch: str) -> MergeRequest | None:
        """The newest merge request from this branch of the repository itself, in any state, or
        None. Never one from a fork: anyone can name a branch there."""
        ...

    def merge_request_notes(self, iid: str) -> list[tuple[int | str, str]]:
        """Its comments, oldest first, with their ids. Only from people with access, as in
        `Board.comments`, and not the host's own system notes. Whole numbers are one rising row
        of ids; text can be in any order."""
        ...

    def own_remarks(self, after: Any) -> tuple[Any, list[Comment]]:
        """As `Board.own_comments`, for the open merge requests from cards' branches only. The
        place to go on from is this host's own, and can be written as JSON."""
        ...


@dataclass(frozen=True)
class BoardConfig:
    kind: str
    repo: str
    states: dict[str, str]
    project_id: str | None = None
    host: str | None = None

    @property
    def address(self) -> str:
        """The repository with its host, such as `github.com/owner/app`."""
        return f"{self.host or self.kind + '.com'}/{self.repo}"


def run_json(command: list[str], *, json_output: bool = True) -> Any:
    name = " ".join(command[:3])
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except FileNotFoundError as error:
        raise TrackerError(f"can't find `{command[0]}`; is it installed?") from error
    except subprocess.TimeoutExpired as error:
        raise TrackerError(f"`{name}` timed out") from error
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise TrackerError(f"`{name}` exited {result.returncode}: {detail}")
    try:
        return json.loads(result.stdout) if json_output else result.stdout
    except ValueError as error:
        raise TrackerError(f"`{name}` didn't return JSON") from error


class Forge:
    """What GitLab and GitHub share: a paged REST API, reached through the forge's own CLI."""

    def __init__(self, config: BoardConfig, cli: str, base: str):
        self.config = config
        self.cli = [cli, "api", *(["--hostname", config.host] if config.host else [])]
        self.base = base
        self.account: int | None = None

    def is_own(self, author: int | None) -> bool:
        """Whether this is the account t3rig is signed in with."""
        if self.account is None:
            self.account = run_json([*self.cli, "user"])["id"]
        return author == self.account

    def trusted(self) -> set[int]:
        """The ids of the accounts whose comments may reach agents. Asked each time, so that
        someone who lost access is out at once."""
        raise NotImplementedError

    def from_trusted(self, rows: list[dict[str, Any]], who: str) -> list[dict[str, Any]]:
        """The comments by people with access. `who` is the key with the author."""
        trusted = self.trusted() if rows else set()
        return [row for row in rows if (row.get(who) or {}).get("id") in trusted]

    def pages(self, path: str, key: str | None = None) -> Iterator[dict[str, Any]]:
        """The rows of a paged list, which some answers hold under a `key`."""
        sep = "&" if "?" in path else "?"
        page = 1
        while True:
            rows = run_json([*self.cli, f"{self.base}{path}{sep}per_page=100&page={page}"])
            if key:
                rows = rows.get(key) if isinstance(rows, dict) else None
            if not isinstance(rows, list):
                raise TrackerError("expected an issue tracker list")
            yield from rows
            if len(rows) < 100:
                return
            page += 1

    def move(self, card: Card, state: str | None) -> None:
        old = card.state if card.state != state else None
        self.update(
            card,
            add=self.config.states[state] if state else None,
            remove=self.config.states[old] if old else None,
        )

    def post(self, path: str, **fields: str) -> Any:
        args = [arg for key, value in fields.items() for arg in ("-f", f"{key}={value}")]
        return run_json([*self.cli, f"{self.base}{path}", "-X", "POST", *args])

    def place(self, labels: frozenset[str]) -> tuple[str | None, tuple[str, ...]]:
        """A card's `state` and `conflict`, from its labels."""
        found = {s: label for s, label in self.config.states.items() if label in labels}
        if len(found) > 1:
            return None, tuple(found.values())
        return next(iter(found), None), ()

    def update(
        self,
        card: Card,
        body: str | None = None,
        add: str | None = None,
        remove: str | None = None,
    ) -> None:
        raise NotImplementedError

    def wanted_labels(self, selectors: list[str]) -> dict[str, str]:
        columns = {name: STATE_COLORS[state] for state, name in self.config.states.items()}
        return columns | dict.fromkeys(selectors, SELECTOR_COLOR)


class GitLab(Forge):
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

    def merge_request(self, branch: str) -> MergeRequest | None:
        path = f"/merge_requests?source_branch={quote(branch, safe='')}&state=all"
        rows = self.pages(f"{path}&order_by=created_at&sort=desc")
        newest = next((row for row in rows if self.from_here(row)), None)
        if newest is None:
            return None
        path = f"{self.base}/merge_requests/{newest['iid']}?with_merge_status_recheck=true"
        row = run_json([*self.cli, path])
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
        # Internal notes stay out: the agent's reply is posted where everyone can read it.
        rows = [
            note
            for note in self.pages(f"{path}/notes?order_by=created_at&sort=asc")
            if not (note.get("system") or note.get("internal") or note.get("confidential"))
        ]
        return [(note["id"], note["body"]) for note in self.from_trusted(rows, "author")]

    def merge_request_notes(self, iid: str) -> list[tuple[int | str, str]]:
        return self.notes(f"/merge_requests/{iid}")

    def close(self, card: Card) -> None:
        run_json(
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

    def comment(self, card_id: str, body: str) -> None:
        self.post(f"/issues/{card_id}/notes", body=without_quick_actions(body))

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
        run_json([*self.cli, f"{self.base}/issues/{card.id}", "-X", "PUT", *args])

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


def without_quick_actions(body: str) -> str:
    """Escape lines GitLab would run as commands, such as `/close` or `/label ~Ready`. Comments
    and specs hold agents' replies, which mustn't be able to approve, close or relabel work."""
    return re.sub(r"(?m)^/(?=[A-Za-z_]+(?:\s|$))", r"\\/", body.replace("\r", ""))


def verdict(results: list[str | None]) -> str | None:
    """One status for GitHub's checks on a commit, from what each ended with. None is a check
    that hasn't finished."""
    if any(result in FAILED for result in results):
        return "failed"
    if None in results:
        return "running"
    if results and all(result in PASSED for result in results):
        return "success"
    return "unclear" if results else None


class GitHub(Forge):
    """GitHub issues, with labels as the columns, and its pull requests as merge requests."""

    def __init__(self, config: BoardConfig):
        super().__init__(config, "gh", f"repos/{config.repo}")

    def cards(self) -> list[Card]:
        cards = []
        for row in self.pages("/issues?state=open"):
            if "pull_request" in row:
                continue
            card_id = str(row["number"])
            labels = frozenset(label["name"] for label in row["labels"])
            body, place = row.get("body") or "", self.place(labels)
            cards.append(Card(card_id, row["title"], body, row["html_url"], labels, *place))
        return cards

    def comments(self, card_id: str) -> list[tuple[int, str]]:
        rows = list(self.pages(f"/issues/{card_id}/comments"))
        return [(row["id"], row["body"] or "") for row in self.from_trusted(rows, "user")]

    def comment_url(self, card: Card, comment_id: int) -> str:
        return f"{card.url}#issuecomment-{comment_id}"

    def trusted(self) -> set[int]:
        return {
            row["id"]
            for row in self.pages("/collaborators")  # Also through teams and organisations.
            if (row.get("permissions") or {}).get("push")
        }

    def from_here(self, row: dict[str, Any]) -> bool:
        """Whether a pull request comes from the repository itself, not from a fork. A deleted
        fork is empty."""
        return (row["head"].get("repo") or {}).get("id") == row["base"]["repo"]["id"]

    def merge_request(self, branch: str) -> MergeRequest | None:
        owner = self.config.repo.partition("/")[0]
        path = f"/pulls?head={owner}:{quote(branch, safe='')}&state=all&sort=created&direction=desc"
        rows = (r for r in self.pages(path) if r["head"]["ref"] == branch and self.from_here(r))
        newest = next(rows, None)
        if newest is None:
            return None
        row = run_json([*self.cli, f"{self.base}/pulls/{newest['number']}"])
        iid, url, sha = str(row["number"]), row["html_url"], row["head"]["sha"]
        if row["state"] != "open":
            return MergeRequest(iid, url, "merged" if row.get("merged_at") else "closed", sha)
        return MergeRequest(
            iid,
            url,
            "opened",
            sha,
            behind=self.behind(row),
            conflict=row.get("mergeable") is False,  # Empty until GitHub has worked it out.
            pipeline=self.checks(sha),
        )

    def behind(self, row: dict[str, Any]) -> bool:
        """Whether a pull request can't be merged because the default branch moved on. GitHub
        gives only one reason, so "blocked" and "draft" can hide this one."""
        state = row.get("mergeable_state")
        if state not in {"blocked", "draft"}:
            return state == "behind"
        default = quote(row["base"]["repo"]["default_branch"], safe="")
        path = f"{self.base}/compare/{default}...{row['head']['sha']}"
        return run_json([*self.cli, path])["behind_by"] > 0

    def checks(self, sha: str) -> str | None:
        """The verdict on a commit's check runs and its older kind, commit statuses."""
        runs = self.pages(f"/commits/{sha}/check-runs", "check_runs")
        results = [r["conclusion"] if r["status"] == "completed" else None for r in runs]
        # Without any, the combined state says "pending", so only the list counts.
        states = [row["state"] for row in self.pages(f"/commits/{sha}/status", "statuses")]
        return verdict(results + [None if state == "pending" else state for state in states])

    def remarks(self, iid: str) -> list[dict[str, Any]]:
        """All comments on a pull request, oldest first. Its three kinds have ids of their own,
        so `key` has the kind too. Those of a review that isn't submitted yet stay out."""
        reviews = list(self.pages(f"/pulls/{iid}/reviews"))
        drafts = {row["id"] for row in reviews if row["state"] == "PENDING"}
        kinds = {
            "conversation": list(self.pages(f"/issues/{iid}/comments")),
            "inline": [
                row
                for row in self.pages(f"/pulls/{iid}/comments")
                if row.get("pull_request_review_id") not in drafts
            ],
            "review": [row for row in reviews if row["id"] not in drafts],
        }
        rows = [
            row | {"key": f"{kind}:{row['id']}", "at": row.get("submitted_at") or row["created_at"]}
            for kind, found in kinds.items()
            for row in found
            if row.get("body")
        ]
        return sorted(rows, key=lambda row: row["at"])

    def merge_request_notes(self, iid: str) -> list[tuple[int | str, str]]:
        return [(row["key"], row["body"]) for row in self.from_trusted(self.remarks(iid), "user")]

    def own_remarks(self, after: Any) -> tuple[Any, list[Comment]]:
        # An inline comment may have got its id while its review was a draft, so a newer one can
        # show up first. That's why the place to go on from is every id that was listed.
        known, listed, found = after or [], [], []
        for pull in list(self.pages("/pulls?state=open")):
            branch = pull["head"]["ref"]
            if not branch.startswith("issue-") or not self.from_here(pull):
                continue
            card_id = branch.removeprefix("issue-")
            for row in self.remarks(str(pull["number"])):
                if self.is_own((row.get("user") or {}).get("id")):
                    listed.append(row["key"])
                    comment = Comment(row["key"], card_id, row["html_url"], row["body"], True)
                    if after is not None and row["key"] not in known:
                        found.append(comment)
        return [key for key in known if key not in listed][-HEARD:] + listed, found

    def close(self, card: Card) -> None:
        run_json([*self.cli, f"{self.base}/issues/{card.id}", "-X", "PATCH", "-f", "state=closed"])

    def own_comments(self, after: int | None) -> tuple[int, list[Comment]]:
        newest, found = after or 0, []
        for row in self.pages("/issues/comments?sort=created&direction=desc"):
            if after is None:
                return row["id"], []
            if row["id"] <= after:
                break
            newest = max(newest, row["id"])
            pull = "/pull/" in row["html_url"]  # GitHub lists those as well.
            if not pull and self.is_own((row.get("user") or {}).get("id")):
                card_id = row["issue_url"].rpartition("/")[2]
                found.append(Comment(row["id"], card_id, row["html_url"], row["body"] or ""))
        return newest, found[::-1]

    def comment(self, card_id: str, body: str) -> None:
        self.post(f"/issues/{card_id}/comments", body=body)

    def update(
        self,
        card: Card,
        body: str | None = None,
        add: str | None = None,
        remove: str | None = None,
    ) -> None:
        repo = f"{self.config.host}/{self.config.repo}" if self.config.host else self.config.repo
        flags = {"--body": body, "--add-label": add, "--remove-label": remove}
        args = [a for flag, value in flags.items() if value is not None for a in (flag, value)]
        run_json(["gh", "issue", "edit", card.id, "--repo", repo, *args], json_output=False)

    def setup(self, selectors: list[str]) -> list[str]:
        existing = {row["name"].casefold() for row in self.pages("/labels")}
        made = []
        for name, color in self.wanted_labels(selectors).items():
            if name.casefold() not in existing:
                self.post("/labels", name=name, color=color.removeprefix("#"))
                made.append(f"label {name}")
        return made


PROJECT = """
query($id:ID!, $cursor:String) {
  node(id:$id) { ... on ProjectV2 {
    field(name:"Status") { ... on ProjectV2SingleSelectField { id options { id name } } }
    items(first:50, after:$cursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id isArchived
        fieldValueByName(name:"Status") { ... on ProjectV2ItemFieldSingleSelectValue { name } }
        content { ... on Issue {
          number title body url state repository { nameWithOwner }
          labels(first:100) { nodes { name } pageInfo { hasNextPage } }
        } }
      }
    }
  } }
}
"""
UPDATE = """
mutation($id:ID!, $item:ID!, $field:ID!, $option:String!) {
  updateProjectV2ItemFieldValue(input:{
    projectId:$id, itemId:$item, fieldId:$field, value:{singleSelectOptionId:$option}
  }) { projectV2Item { id } }
}
"""


class GitHubProject(GitHub):
    """Use Projects v2 Status, scoped to issues belonging to the configured repository."""

    def graphql(self, query: str, **variables: str) -> dict[str, Any]:
        args = [*self.cli, "graphql", "-f", f"query={query}", "-f", f"id={self.config.project_id}"]
        for key, value in variables.items():
            args.extend(["-f", f"{key}={value}"])
        result = run_json(args)
        if result.get("errors") or not result.get("data"):
            raise TrackerError(f"GitHub Project request failed: {result.get('errors')}")
        return result["data"]

    def cards(self) -> list[Card]:
        self.items = {}
        cards = []
        cursor = {}
        states = {v: k for k, v in self.config.states.items()}
        while True:
            project = self.graphql(PROJECT, **cursor).get("node")
            if not project or not project.get("field"):
                raise TrackerError("GitHub Project or its Status field is unavailable")
            self.field = project["field"]["id"]
            self.options = {o["name"]: o["id"] for o in project["field"]["options"]}
            missing = states.keys() - self.options.keys()
            if missing:
                raise TrackerError(f"missing Status options: {sorted(missing)}")
            for item in project["items"]["nodes"]:
                row = item.get("content") or {}
                if (
                    item["isArchived"]
                    or row.get("state") != "OPEN"
                    or (
                        row["repository"]["nameWithOwner"].casefold() != self.config.repo.casefold()
                    )
                ):
                    continue
                if row["labels"]["pageInfo"]["hasNextPage"]:
                    raise TrackerError(f"too many labels on #{row['number']}")
                card_id = str(row["number"])
                self.items[card_id] = item["id"]
                status = (item.get("fieldValueByName") or {}).get("name")
                labels = frozenset(x["name"] for x in row["labels"]["nodes"])
                cards.append(
                    Card(card_id, row["title"], row["body"], row["url"], labels, states.get(status))
                )
            page = project["items"]["pageInfo"]
            if not page["hasNextPage"]:
                return cards
            cursor = {"cursor": page["endCursor"]}

    def move(self, card: Card, state: str | None) -> None:
        if state is None:
            raise TrackerError("clear the card's Status in the GitHub Project instead")
        self.graphql(
            UPDATE,
            item=self.items[card.id],
            field=self.field,
            option=self.options[self.config.states[state]],
        )

    def wanted_labels(self, selectors: list[str]) -> dict[str, str]:
        return dict.fromkeys(selectors, SELECTOR_COLOR)  # The columns are Status options.


def github(config: BoardConfig) -> Board:
    return GitHubProject(config) if config.project_id else GitHub(config)


ADAPTERS: dict[str, Callable[[BoardConfig], Board]] = {"gitlab": GitLab, "github": github}
