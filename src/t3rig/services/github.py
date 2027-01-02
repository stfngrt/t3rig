"""GitHub: issues with labels or a GitHub Project's Status as columns, and pull requests. Reached
through `gh`."""

import re
from collections.abc import Iterator
from dataclasses import replace
from functools import partial
from typing import Any
from urllib.parse import quote

from t3rig.services import forge
from t3rig.services.boards import (
    BoardConfig,
    Card,
    Check,
    Comment,
    MergeRequest,
    Missing,
    Service,
    TrackerError,
    same_text,
)

# What GitHub's check runs and commit statuses end with. The rest, such as "cancelled", is neither.
PASSED = {"success", "skipped", "neutral"}
FAILED = {"failure", "timed_out", "startup_failure", "error"}
HEARD = 500  # How many ids of comments on merge requests that aren't open any more are kept.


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


def called(name: str, result: str | None) -> Check:
    """A check by its name. `result` is as in `verdict`."""
    if result == "skipped":
        return Check(name, result)
    found = {"failed": "failed", "running": "running", "success": "passed"}
    return Check(name, found.get(verdict([result]) or "", "unclear"))


def rollup(commits: list[dict[str, Any]]) -> tuple[str | None, tuple[Check, ...]]:
    """The `verdict` on the checks of a pull request's newest commit, as GraphQL gives them, and
    each of them."""
    checks = commits[0]["commit"]["statusCheckRollup"] if commits else None
    if not checks:
        return None, ()
    results: list[str | None] = []
    names = []
    for check in checks["contexts"]["nodes"]:
        if "state" in check:
            unfinished, ended = check["state"] in {"PENDING", "EXPECTED"}, check["state"]
        else:
            unfinished, ended = check["status"] != "COMPLETED", check["conclusion"]
        results.append(None if unfinished else (ended or "").lower())
        names.append(check.get("name") or check.get("context") or "a check without a name")
    if checks["contexts"]["pageInfo"]["hasNextPage"]:
        results.append("not listed")  # So it never counts as passed.
        names.append("more that aren't listed")
    return verdict(results), tuple(map(called, names, results))


# There's no order by the time of the merge or the close, so more are asked for than are listed.
# `rules` are the newer kind of branch protection. The older one is empty for an account that may
# not read it.
GITHUB_REQUESTS = """
query($owner:String!, $name:String!, $cursor:String) {
  repository(owner:$owner, name:$name) {
    open: pullRequests(states:OPEN, first:50, after:$cursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        ...facts
        mergeable mergeStateStatus isDraft reviewDecision additions deletions changedFiles
        baseRef {
          branchProtectionRule { requiresConversationResolution }
          rules(first:100) { nodes { parameters {
            ... on PullRequestParameters { requiredReviewThreadResolution }
          } } }
        }
        reviewThreads(last:100) { nodes { isResolved } }
        commits(last:1) { nodes { commit { statusCheckRollup { contexts(first:100) {
          pageInfo { hasNextPage }
          nodes {
            ... on CheckRun { name status conclusion }
            ... on StatusContext { context state }
          }
        } } } } }
      }
    }
    merged: pullRequests(states:MERGED, first:50, orderBy:{field:UPDATED_AT, direction:DESC}) {
      nodes { ...facts }
    }
    closed: pullRequests(states:CLOSED, first:50, orderBy:{field:UPDATED_AT, direction:DESC}) {
      nodes { ...facts }
    }
  }
}
fragment facts on PullRequest {
  number title url state createdAt mergedAt closedAt headRefName headRefOid isCrossRepository
}
"""


class GitHub(forge.Forge):
    """GitHub issues, with labels as the columns, and its pull requests as merge requests."""

    def __init__(self, config: BoardConfig):
        super().__init__(config, "gh", f"repos/{config.repo}")

    def cards(self) -> list[Card]:
        cards = [self.read(row) for row in self.issues()]
        return [self.placed(card) for card in cards]

    def issues(self) -> Iterator[dict[str, Any]]:
        """The open ones. GitHub lists pull requests with them."""
        return (row for row in self.pages("/issues?state=open") if "pull_request" not in row)

    def read(self, row: dict[str, Any]) -> Card:
        """An issue as a card, without where it is."""
        labels = frozenset(label["name"] for label in row["labels"])
        body = row.get("body") or ""
        return Card(str(row["number"]), row["title"], body, row["html_url"], labels, None)

    def placed(self, card: Card) -> Card:
        state, conflict = self.place(card.labels)
        return replace(card, state=state, conflict=conflict)

    def card(self, card_id: str) -> Card:
        row = forge.run_json([*self.cli, f"{self.base}/issues/{quote(card_id, safe='')}"])
        if "pull_request" in row:
            raise Missing(f"{card_id} is a pull request")
        return self.read(row)

    def create(self, title: str, body: str, label: str | None, again: bool) -> Card:
        return self.placed(self.read(self.issue(title, body, label, again)))

    def issue(self, title: str, body: str, label: str | None, again: bool) -> dict[str, Any]:
        """The new issue, or the one that's there already. See `Board.create`."""
        for row in self.issues() if again else ():
            if same_text(row["title"], title) and same_text(row.get("body") or "", body):
                return row
        fields = {"title": title, "body": body} | ({"labels[]": label} if label else {})
        return self.post("/issues", **fields)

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

    def commit_url(self, sha: str) -> str:
        return f"https://{self.config.host or SERVICE.host}/{self.config.repo}/commit/{sha}"

    def changes_url(self, request_url: str) -> str:
        return f"{request_url}/files"

    def merge_request(self, branch: str) -> MergeRequest | None:
        owner = self.config.repo.partition("/")[0]
        path = f"/pulls?head={owner}:{quote(branch, safe='')}&state=all&sort=created&direction=desc"
        rows = (r for r in self.pages(path) if r["head"]["ref"] == branch and self.from_here(r))
        newest = next(rows, None)
        if newest is None:
            return None
        row = forge.run_json([*self.cli, f"{self.base}/pulls/{newest['number']}"])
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

    def merge_requests(self) -> list[MergeRequest]:
        owner, _, name = self.config.repo.partition("/")
        rows = list(self.listed(GITHUB_REQUESTS, owner=owner, name=name))
        hidden = [
            row["headRefOid"]
            for row in rows
            if row["state"] == "OPEN" and (row["isDraft"] or row["mergeStateStatus"] == "BLOCKED")
        ]
        behind = self.all_behind(owner, name, hidden) if hidden else set()
        return [self.described(row, row["headRefOid"] in behind) for row in rows]

    def every_merge_request(self, page: int) -> list[MergeRequest]:
        return [
            MergeRequest(
                str(row["number"]),
                row["html_url"],
                "merged"
                if row.get("merged_at")
                else {"open": "opened"}.get(row["state"], "closed"),
                row["head"]["sha"],
                title=row["title"],
                branch=row["head"]["ref"] if self.from_here(row) else None,
                opened=row["created_at"],
                merged=row.get("merged_at") or "",
                closed="" if row.get("merged_at") else row.get("closed_at") or "",
            )
            for row in self.page("/pulls?state=all&sort=created&direction=desc", page)
        ]

    def all_behind(self, owner: str, name: str, shas: list[str]) -> set[str]:
        """Which of these commits miss some of the default branch, in one request. See `behind`."""
        asked = " ".join(
            f'c{i}: compare(headRef:"{sha}") {{ behindBy }}' for i, sha in enumerate(shas)
        )
        text = "query($owner:String!, $name:String!) { repository(owner:$owner, name:$name) "
        text += f"{{ defaultBranchRef {{ {asked} }} }} }}"
        found = self.query(text, owner=owner, name=name)["repository"]["defaultBranchRef"]
        return {sha for i, sha in enumerate(shas) if found[f"c{i}"]["behindBy"] > 0}

    def described(self, row: dict[str, Any], behind: bool) -> MergeRequest:
        """A pull request from `GITHUB_REQUESTS`. `behind`: it's blocked, and misses commits."""
        about = MergeRequest(
            str(row["number"]),
            row["url"],
            {"OPEN": "opened"}.get(row["state"], row["state"].lower()),
            row["headRefOid"],
            title=row["title"],
            size=(row["additions"], row["deletions"], row["changedFiles"])
            if all(row.get(key) is not None for key in ("additions", "deletions", "changedFiles"))
            else None,
            branch=None if row["isCrossRepository"] else row["headRefName"],
            opened=row["createdAt"],
            merged=row["mergedAt"] or "",
            closed=row["closedAt"] or "" if row["state"] == "CLOSED" else "",
        )
        if about.state != "opened":
            return about
        state = row["mergeStateStatus"]
        pipeline, checks = rollup(row["commits"]["nodes"])
        base = row["baseRef"] or {}
        rules = [rule["parameters"] or {} for rule in (base.get("rules") or {}).get("nodes", [])]
        resolving = (base.get("branchProtectionRule") or {}).get(
            "requiresConversationResolution"
        ) or any(rule.get("requiredReviewThreadResolution") for rule in rules)
        refused = ""
        if row["isDraft"]:
            refused = "It's still a draft"
        elif state == "BLOCKED":
            refused = {
                "CHANGES_REQUESTED": "A reviewer asked for changes",
                "REVIEW_REQUIRED": "It still needs an approving review",
            }.get(row["reviewDecision"], "")
            if not refused and pipeline == "unclear":
                refused = "One of its checks ended without passing, or waits for a person"
            elif not refused and pipeline != "running":
                refused = "GitHub blocks it without saying why"
        return replace(
            about,
            behind=behind or state == "BEHIND",
            conflict=row["mergeable"] == "CONFLICTING" or state == "DIRTY",
            pipeline=pipeline,
            checks=checks,
            comments=bool(resolving)
            and not all(thread["isResolved"] for thread in row["reviewThreads"]["nodes"]),
            refused=refused,
            mergeable=state in {"CLEAN", "HAS_HOOKS"},
        )

    def behind(self, row: dict[str, Any]) -> bool:
        """Whether a pull request can't be merged because the default branch moved on. GitHub
        gives only one reason, so "blocked" and "draft" can hide this one."""
        state = row.get("mergeable_state")
        if state not in {"blocked", "draft"}:
            return state == "behind"
        default = quote(row["base"]["repo"]["default_branch"], safe="")
        path = f"{self.base}/compare/{default}...{row['head']['sha']}"
        return forge.run_json([*self.cli, path])["behind_by"] > 0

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
        forge.run_json(
            [*self.cli, f"{self.base}/issues/{card.id}", "-X", "PATCH", "-f", "state=closed"]
        )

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
        forge.run_json(["gh", "issue", "edit", card.id, "--repo", repo, *args], json_output=False)

    def setup(self, selectors: list[str]) -> list[str]:
        existing = {row["name"].casefold() for row in self.pages("/labels")}
        made = []
        for name, color in self.wanted_labels(selectors).items():
            if name.casefold() not in existing:
                self.post("/labels", name=name, color=color.removeprefix("#"))
                made.append(f"label {name}")
        return made

    def create_label(self, name: str) -> None:
        if name.casefold() not in {label.name.casefold() for label in self.labels()}:
            self.post("/labels", name=name, color=forge.SELECTOR_COLOR.removeprefix("#"))

    def change_label(self, name: str, color: str, description: str) -> None:
        fields = {"color": color.removeprefix("#"), "description": description}
        self.send("PATCH", f"/labels/{quote(name, safe='')}", **fields)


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
ADD = """
mutation($id:ID!, $issue:ID!) {
  addProjectV2ItemById(input:{projectId:$id, contentId:$issue}) { item { id } }
}
"""


class GitHubProject(GitHub):
    """Use Projects v2 Status, scoped to issues belonging to the configured repository."""

    def graphql(self, query: str, **variables: str) -> dict[str, Any]:
        return self.query(query, id=self.config.project_id, **variables)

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

    def create(self, title: str, body: str, label: str | None, again: bool) -> Card:
        there = {card.id: card for card in self.cards()}  # It's also what `move` needs.
        row = self.issue(title, body, label, again)
        card = self.read(row)
        if card.id not in there:  # Also if an earlier try got only as far as the issue.
            added = self.graphql(ADD, issue=row["node_id"])["addProjectV2ItemById"]["item"]
            self.items[card.id] = added["id"]
        return there.get(card.id, card)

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
        return dict.fromkeys(selectors, forge.SELECTOR_COLOR)  # The columns are Status options.


def connect(config: BoardConfig) -> GitHub:
    return GitHubProject(config) if config.project_id else GitHub(config)


def problem(config: BoardConfig, where: str) -> str | None:
    if not forge.is_path(config.repo) or config.repo.count("/") != 1:
        return f"expected {where}.repo like owner/repo"
    return None


SERVICE = Service(
    name="GitHub",
    host="github.com",
    connect=connect,
    problem=problem,
    program="gh",
    sign_in=partial(forge.auth_login, "gh"),
    is_upload=lambda path: re.fullmatch(r"/user-attachments/assets/[0-9a-f-]+", path) is not None,
)
