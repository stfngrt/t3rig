"""Translate remote issue boards into a small, provider-independent task interface."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

from t3rig.tracker import TrackerError, _run_json


@dataclass(frozen=True)
class Card:
    number: int
    title: str
    body: str
    url: str
    labels: frozenset[str]
    state: str | None


class Board(Protocol):
    def cards(self) -> list[Card]:
        """Open issues in this project's scope. A missing card withdraws authorization."""
        ...

    def comments(self, number: int) -> list[str]: ...
    def comment(self, number: int, body: str) -> None: ...
    def move(self, card: Card, state: str) -> None: ...


@dataclass(frozen=True)
class BoardConfig:
    kind: str
    repo: str
    states: dict[str, str]
    project_id: str | None = None
    host: str | None = None


class Labels:
    """Issue labels are the columns for GitLab and for GitHub without Projects."""

    def __init__(self, config: BoardConfig):
        self.config = config
        self.github = config.kind == "github"
        self.cli = ["gh" if self.github else "glab", "api"]
        if config.host:
            self.cli.extend(["--hostname", config.host])
        self.base = (
            f"repos/{config.repo}" if self.github else f"projects/{quote(config.repo, safe='')}"
        ) + "/issues"

    def pages(self, path: str) -> Iterator[dict[str, Any]]:
        sep = "&" if "?" in path else "?"
        page = 1
        while True:
            rows = _run_json([*self.cli, f"{self.base}{path}{sep}per_page=100&page={page}"])
            if not isinstance(rows, list):
                raise TrackerError("expected an issue tracker list")
            yield from rows
            if len(rows) < 100:
                return
            page += 1

    def cards(self) -> list[Card]:
        cards = []
        for row in self.pages("?state=open" if self.github else "?state=opened"):
            if "pull_request" in row:
                continue
            labels = frozenset(x["name"] if self.github else x for x in row["labels"])
            states = [s for s, label in self.config.states.items() if label in labels]
            number = row["number" if self.github else "iid"]
            if len(states) > 1:
                raise TrackerError(f"#{number} has conflicting workflow labels: {states}")
            cards.append(
                Card(
                    number,
                    row["title"],
                    row.get("body" if self.github else "description") or "",
                    row["html_url" if self.github else "web_url"],
                    labels,
                    states[0] if states else None,
                )
            )
        return cards

    def comments(self, number: int) -> list[str]:
        suffix = "comments" if self.github else "notes?order_by=created_at&sort=asc"
        return [r["body"] for r in self.pages(f"/{number}/{suffix}") if not r.get("system")]

    def comment(self, number: int, body: str) -> None:
        suffix = "comments" if self.github else "notes"
        _run_json([*self.cli, f"{self.base}/{number}/{suffix}", "-f", f"body={body}"])

    def move(self, card: Card, state: str) -> None:
        target = self.config.states[state]
        old = self.config.states[card.state] if card.state else None
        if self.github:
            repo = self.config.repo
            if self.config.host:
                repo = f"{self.config.host}/{repo}"
            args = ["gh", "issue", "edit", str(card.number), "--repo", repo, "--add-label", target]
            if old:
                args.extend(["--remove-label", old])
            _run_json(args, json_output=False)
        else:
            args = [
                *self.cli,
                f"{self.base}/{card.number}",
                "-X",
                "PUT",
                "-f",
                f"add_labels={target}",
            ]
            if old:
                args.extend(["-f", f"remove_labels={old}"])
            _run_json(args)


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


class GitHubProject(Labels):
    """Use Projects v2 Status, scoped to issues belonging to the configured repository."""

    def graphql(self, query: str, **variables: str) -> dict[str, Any]:
        args = [*self.cli, "graphql", "-f", f"query={query}", "-f", f"id={self.config.project_id}"]
        for key, value in variables.items():
            args.extend(["-f", f"{key}={value}"])
        result = _run_json(args)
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
                self.items[row["number"]] = item["id"]
                status = (item.get("fieldValueByName") or {}).get("name")
                cards.append(
                    Card(
                        row["number"],
                        row["title"],
                        row["body"],
                        row["url"],
                        frozenset(x["name"] for x in row["labels"]["nodes"]),
                        states.get(status),
                    )
                )
            page = project["items"]["pageInfo"]
            if not page["hasNextPage"]:
                return cards
            cursor = {"cursor": page["endCursor"]}

    def move(self, card: Card, state: str) -> None:
        self.graphql(
            UPDATE,
            item=self.items[card.number],
            field=self.field,
            option=self.options[self.config.states[state]],
        )


def github(config: BoardConfig) -> Board:
    return GitHubProject(config) if config.project_id else Labels(config)


ADAPTERS: dict[str, Callable[[BoardConfig], Board]] = {"github": github, "gitlab": Labels}
