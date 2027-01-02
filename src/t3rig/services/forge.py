"""What GitLab and GitHub share: a paged REST API, reached through the service's own program."""

import json
import re
import subprocess
from collections.abc import Iterator
from typing import Any

from t3rig.services.boards import MERGED, BoardConfig, Card, Label, Missing, TrackerError

TIMEOUT_SECONDS = 60
STATE_COLORS = {
    "ready": "#1f75cb",
    "running": "#c17d10",
    "review": "#7b58cf",
    "blocked": "#dd2b0e",
    "approve": "#2f6f9f",
    "done": "#108548",
}
SELECTOR_COLOR = "#737278"


def auth_login(program: str, host: str | None) -> str:
    return f"{program} auth login" + (f" --hostname {host}" if host else "")


def is_path(repo: str) -> bool:
    """Whether `repo` looks like `owner/repo`, also with more parts."""
    parts = re.fullmatch(r"[\w.-]+(?:/[\w.-]+)+", repo)
    return bool(parts) and not set(repo.split("/")) & {".", ".."}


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
        # Both programs end their error like this. 410 is GitHub's for a deleted issue.
        failure = Missing if re.search(r"\(HTTP (404|410)\)", detail) else TrackerError
        raise failure(f"`{name}` exited {result.returncode}: {detail}")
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
        page = 1
        while True:
            rows = self.page(path, page, key)
            yield from rows
            if len(rows) < 100:
                return
            page += 1

    def page(self, path: str, page: int, key: str | None = None) -> list[dict[str, Any]]:
        """One page of a list."""
        sep = "&" if "?" in path else "?"
        rows = run_json([*self.cli, f"{self.base}{path}{sep}per_page=100&page={page}"])
        if key:
            rows = rows.get(key) if isinstance(rows, dict) else None
        if not isinstance(rows, list):
            raise TrackerError("expected an issue tracker list")
        return rows

    def query(self, text: str, **variables: str) -> dict[str, Any]:
        """The data that a GraphQL query, or a mutation, gives."""
        fields = {"query": text, **variables}
        args = [arg for key, value in fields.items() for arg in ("-f", f"{key}={value}")]
        result = run_json([*self.cli, "graphql", *args])
        if result.get("errors") or not result.get("data"):
            raise TrackerError(f"`{self.cli[0]} api graphql` failed: {result.get('errors')}")
        return result["data"]

    def listed(self, text: str, **variables: str) -> Iterator[dict[str, Any]]:
        """The merge requests that this query gives: all `open` ones, page by page, and once the
        `merged` and the `closed` ones, the last one first."""
        cursor: dict[str, str] = {}
        while True:
            found = next(iter(self.query(text, **variables, **cursor).values()))
            if found is None:
                raise TrackerError(f"can't read the merge requests of {self.config.repo}")
            yield from found["open"]["nodes"]
            if not cursor:
                for ended, at in (("merged", "mergedAt"), ("closed", "closedAt")):
                    rows = found[ended]["nodes"]
                    yield from sorted(rows, key=lambda row: row[at], reverse=True)[:MERGED]
            page = found["open"]["pageInfo"]
            if not page["hasNextPage"]:
                return
            cursor = {"cursor": page["endCursor"]}

    def move(self, card: Card, state: str | None) -> None:
        old = card.state if card.state != state else None
        self.update(
            card,
            add=self.config.states[state] if state else None,
            remove=self.config.states[old] if old else None,
        )

    def stored(self, body: str) -> str:
        return body

    def post(self, path: str, **fields: str) -> Any:
        return self.send("POST", path, **fields)

    def send(self, method: str, path: str, **fields: str) -> Any:
        args = [arg for key, value in fields.items() for arg in ("-f", f"{key}={value}")]
        return run_json([*self.cli, f"{self.base}{path}", "-X", method, *args])

    def labels(self) -> list[Label]:
        return [
            Label(
                row["name"],
                "#" + (row.get("color") or "").removeprefix("#").lower(),
                row.get("description") or "",
            )
            for row in self.pages("/labels")
        ]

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
