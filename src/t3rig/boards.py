"""Issue boards behind one small interface. The tracker owns the board; t3rig reads and moves cards.

To add a tracker, implement `Board` and register it in `ADAPTERS`. Nothing else knows which tracker
is in use.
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

    id: int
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
        """A card's comments, oldest first, with their ids."""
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
    pipeline: str | None = None  # Its newest pipeline's status, such as "running" or "failed".


class Merging(Protocol):
    """What a board that has merge requests can do as well. Only GitLab, for now."""

    def merge_request(self, branch: str) -> MergeRequest | None:
        """The newest merge request from this branch, in any state, or None."""
        ...

    def merge_request_notes(self, iid: str) -> list[tuple[int, str]]:
        """Its comments, oldest first, with their ids. Not GitLab's own system notes."""
        ...

    def close(self, card: Card) -> None: ...


@dataclass(frozen=True)
class BoardConfig:
    kind: str
    repo: str
    states: dict[str, str]
    project_id: str | None = None
    host: str | None = None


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

    def pages(self, path: str) -> Iterator[dict[str, Any]]:
        sep = "&" if "?" in path else "?"
        page = 1
        while True:
            rows = run_json([*self.cli, f"{self.base}{path}{sep}per_page=100&page={page}"])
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
        rows = run_json(
            [
                *self.cli,
                f"{self.base}/merge_requests?source_branch={quote(branch, safe='')}"
                "&state=all&order_by=created_at&sort=desc&per_page=1",
            ]
        )
        if not isinstance(rows, list):
            raise TrackerError("expected a list of merge requests")
        if not rows:
            return None
        row = run_json(
            [
                *self.cli,
                f"{self.base}/merge_requests/{rows[0]['iid']}?with_merge_status_recheck=true",
            ]
        )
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

    def merge_request_notes(self, iid: str) -> list[tuple[int, str]]:
        return [
            (note["id"], note["body"])
            for note in self.pages(f"/merge_requests/{iid}/notes?order_by=created_at&sort=asc")
            if not (note.get("system") or note.get("internal") or note.get("confidential"))
        ]

    def close(self, card: Card) -> None:
        run_json(
            [*self.cli, f"{self.base}/issues/{card.id}", "-X", "PUT", "-f", "state_event=close"]
        )

    def comments(self, card_id: str) -> list[tuple[int, str]]:
        # Internal notes stay out: the agent's reply is posted where everyone can read it.
        return [
            (note["id"], note["body"])
            for note in self.pages(f"/issues/{card_id}/notes?order_by=created_at&sort=asc")
            if not (note.get("system") or note.get("internal") or note.get("confidential"))
        ]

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
            if row["source_branch"].startswith("issue-")
        }
        found = []
        for note in reversed(notes):
            merging = note["noteable_type"] == "MergeRequest"
            if place := (requests if merging else cards).get(note["noteable_iid"]):
                url = f"{place[1]}#note_{note['id']}"
                found.append(Comment(note["id"], place[0], url, note["body"], merging))
        return newest, found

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


class GitHub(Forge):
    """GitHub issues, with labels as the columns."""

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
        return [(row["id"], row["body"]) for row in self.pages(f"/issues/{card_id}/comments")]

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
