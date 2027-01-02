"""Throwaway projects to try t3rig on, with stand-ins for GitLab, GitHub and T3.

Each has its own folder with a git remote, a checkout, t3rig's state and the programs `glab`, `gh`
and `t3`, which ask one small server that also answers as T3's /mcp. The real `t3rig` command runs
against them. You play the operator and the agents. How to use it: docs/development.md.

If something is missing, add it here instead of writing other stand-ins. An unknown call fails with
its name. It needs Linux, for /proc.
"""

import argparse
import http.server
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from t3rig.cli import build_parser, typed_beside
from t3rig.config.project import Project, load_project
from t3rig.services import repo_address
from t3rig.t3.mcp import ACCESS_LEVELS
from t3rig.t3.threads import MAX_MESSAGE, TaskError, is_busy, length

REPO = "example/app"  # The only one the stand-ins know.
REAL_PORT = 8765
SIGN_IN_HOURS = 24 * 30  # As long as T3's.
READ_SECONDS = 2  # For a tasks.yaml that git is just writing.
COMMAND_SECONDS = 120  # For a t3rig command, and a request to the stand-ins.
START_SECONDS = 30
STOP_SECONDS = 15
LIFE_SECONDS = 4 * 60 * 60  # Then a forgotten try-out stops itself.
MARK = "T3RIG_TRYOUT"  # In the environment of every process of a try-out, with its folder.
TASKS = """\
tracker:
  kind: gitlab
  repo: example/app
  states: {ready: Ready, running: In progress, review: In review, blocked: Needs answer,
           approve: Approve, done: Done}
code: {kind: github, repo: example/app}
default_workflow: change
merge_requests: true
go_live: {run: echo "$T3RIG_CARD $T3RIG_AFTER" >> ../live.txt, check: test -s ../live.txt}
workflows:
  small: {steps: [implement]}
  change: {steps: [ready-check, implement, review], reviews: 1}
  careful: {steps: [ready-check, implement, review, try-it], reviews: 1}
  build: {steps: [implement, review], reviews: 1}
  spec: {steps: [spec, challenge], reviews: 1, then: build}
tasks:
  ready-check: {provider: claude-code, mode: auto, talks: true, waits: true,
                instructions: Ask first.}
  implement: {provider: claude-code, mode: auto, talks: true, instructions: Build it.}
  review: {provider: claude-code, mode: auto, returns_to: implement, instructions: Review it.}
  try-it: {provider: claude-code, mode: auto, returns_to: implement, instructions: Use it.}
  spec: {provider: claude-code, mode: auto, talks: true, writes_spec: true,
         instructions: Write a spec.}
  challenge: {provider: claude-code, mode: auto, returns_to: spec, comments: false,
              instructions: Check the spec.}
  paper: {provider: claude-code, mode: auto, instructions: Write the paper.}
"""
CHECKS = ("lint", "test")  # Their names. All end alike.
REPOSITORY = Path(__file__).resolve().parents[2]
SERVICE = "t3rig"  # The only one that the stand-in for systemd knows. It's never the real one.
RESTART_SECONDS = 10  # As in the real service: when systemd starts it again after a crash.
HELPER_SECONDS = 10  # How long t3rig.update waits here for a new version's first poll.
BROKEN_SECONDS = {"polling": 5, "starting": 1}  # For one that never does.
ITSELF = """\
go_live: {run: uv run python -m t3rig.update start --service t3rig,
          check: uv run python -m t3rig.update status}
"""
# Put into a version of t3rig, so that it starts and serves its page, but never polls.
NEVER_POLLS = """

def _fails(self):
    raise TrackerError("this version never polls")


Scheduler.work = _fails
"""
# Instead of its command line: it ends before it reads or writes anything.
NEVER_STARTS = 'raise SystemExit("this version can\'t start")\n'
# `systemctl` and `systemd-run`, which this file answers, and `uv run` with the t3rig in `app`.
SYSTEM = """\
#!/bin/sh
unset PYTHONPATH
exec '{python}' '{file}' {name} '{folder}' "$@"
"""
UV = """\
#!/bin/sh
[ "$1 $2" = "run python" ] || {{ echo "the stand-in for uv doesn't know $*" >&2; exit 1; }}
shift 2
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH='{source}' exec '{python}' "$@"
"""
# `glab`, `gh` and `t3`, and for `git` the remote's side of a fetch. Plain sockets, because t3rig
# starts many of these and they load faster.
PROGRAM = """\
#!{python} -ISE
import json, os, socket, sys, time
body = {{"program": {name!r}, "args": sys.argv[1:]}}
body["stdin"] = sys.stdin.read() if sys.argv[-1] == "-" else ""
body = json.dumps(body).encode()
try:
    with socket.create_connection(("127.0.0.1", {port}), timeout=50) as s:
        s.sendall(b"POST /program HTTP/1.0\\r\\nContent-Length: %d\\r\\n\\r\\n" % len(body) + body)
        said = json.loads(s.makefile("rb").read().partition(b"\\r\\n\\r\\n")[2])
except (OSError, ValueError) as error:
    sys.exit(f"the try-out's stand-ins don't answer: {{error}}")
if "error" in said:
    sys.exit(said["error"])
if "hangs" in said:
    time.sleep({life})
if {name!r} == "git":
    os.execvp("git-upload-pack", ["git-upload-pack", *sys.argv[1:]])
print(json.dumps(said["result"]))
"""


GH_FLAGS = {  # Of `gh issue edit`, as GitLab calls the same.
    "--body": "description",
    "--add-label": "add_labels",
    "--remove-label": "remove_labels",
}


class Hangs(Exception):
    """This call never gets an answer, as the tester asked."""


class Refused(Exception):
    """What was asked can't be done. Its text is for the tester, or for t3rig as the program's
    error."""


def git(folder: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=30
    )
    if result.returncode:
        raise Refused(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def until(holds: Callable[[], Any], seconds: float) -> Any:
    """What `holds` returns once that's true, or its last answer when the time is up."""
    deadline = time.monotonic() + seconds
    while not (found := holds()) and time.monotonic() < deadline:
        time.sleep(0.05)
    return found


def load(tasks: Path) -> Project:
    """The project in this file. While t3rig goes live, git writes the one in `app`, which is gone
    or empty for a moment, so one that can't be used is read again."""
    deadline = time.monotonic() + READ_SECONDS
    while True:
        try:
            return load_project(tasks)
        except (TaskError, OSError):
            if time.monotonic() > deadline:
                raise
        time.sleep(0.05)


# --- The stand-ins: one server for each try-out.


def put_version(folder: Path, version: str, broken: str | None = None) -> None:
    """Put t3rig's own code into the folder: a commit's, or for "." this checkout's as it is."""
    source = folder / "src" / "t3rig"
    shutil.rmtree(source, ignore_errors=True)
    if version == ".":
        ignored = shutil.ignore_patterns("__pycache__")
        shutil.copytree(REPOSITORY / "src" / "t3rig", source, ignore=ignored)
    else:
        command = ["git", "-C", str(REPOSITORY), "archive", version, "src/t3rig"]
        packed = subprocess.run(command, capture_output=True, timeout=30)
        if packed.returncode:
            raise Refused(f"there's no version {version}: {packed.stderr.decode().strip()}")
        with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as archive:
            archive.extractall(folder, filter="data")
    if broken == "starting":
        (source / "cli.py").write_text(NEVER_STARTS)
    elif broken:
        with (source / "work" / "scheduler.py").open("a") as code:
            code.write(NEVER_POLLS)


class StandIns:
    """The board, the code host and T3 of one try-out, in memory. Everyone has the account 1."""

    def __init__(self, folder: Path) -> None:
        self.app, self.remote, self.folder = folder / "app", folder / "remote.git", folder
        self.cards: dict[str, dict[str, Any]] = {}
        self.notes: list[dict[str, Any]] = []  # Comments on cards, oldest first.
        self.pulls: dict[str, dict[str, Any]] = {}  # By card.
        self.remarks: list[dict[str, Any]] = []  # Comments on pull requests.
        self.checks: dict[str, str] = {}  # How a commit's checks ended, if not with success.
        self.threads: dict[str, dict[str, Any]] = {}
        self.messages: dict[str, list[dict[str, str]]] = {}
        self.labels: dict[str, dict[str, Any]] = {}  # None until `t3rig setup`, or its pages.
        self.board: dict[str, Any] | None = None
        self.failing: dict[str, int] = {}
        self.hanging: dict[str, int] = {}
        self.tokens: dict[str, float] = {}  # Each T3 sign-in, with when it ends.
        self.codes: set[str] = set()  # For signing in, each once.
        self.last = 0
        self.thread("lead", title="The lead")

    def next(self) -> int:
        self.last += 1
        return self.last

    def fail(self, what: str) -> None:
        if self.failing.get(what):
            self.failing[what] -= 1
            raise Refused(f"{what} fails, as the tester asked")

    # What t3rig calls.

    def program(self, program: str, args: list[str], stdin: str) -> Any:
        self.fail(program)
        moves = any(x.startswith(("add_labels", "remove_labels", "--add-label")) for x in args)
        for what in (program, *(["move"] if moves else [])):
            if self.hanging.get(what):
                self.hanging[what] -= 1
                raise Hangs
        if program == "git":
            return None
        if program == "t3":
            return self.t3(args, stdin)
        if args[:2] == ["issue", "edit"]:
            flags = dict(zip(args[5::2], args[6::2], strict=True))
            fields = {GH_FLAGS[flag]: value for flag, value in flags.items()}
            return self.glab("PUT", f"/issues/{args[2]}", {}, fields)
        if args[0] != "api":
            raise Refused(f"the stand-in for {program} doesn't know {args}")
        url = urllib.parse.urlparse(args[1])
        method = args[args.index("-X") + 1] if "-X" in args else "GET"
        fields = dict(v.split("=", 1) for f, v in zip(args, args[1:], strict=False) if f == "-f")
        query = urllib.parse.parse_qs(url.query)
        if url.path == "user":
            return {"id": 1}
        if (program, url.path) == ("gh", "graphql"):
            return {"data": {"repository": self.graphql(fields["query"])}}
        found = (self.glab if program == "glab" else self.gh)(method, url.path, query, fields)
        if isinstance(found, list) and "page" in query:
            size, page = int(query["per_page"][0]), int(query["page"][0])
            return found[size * (page - 1) : size * page]
        return found

    def glab(self, method: str, path: str, query: dict[str, Any], fields: dict[str, str]) -> Any:
        path = path.removeprefix(f"projects/{REPO.replace('/', '%2F')}")
        found = re.fullmatch(r"/issues/(\d+)(/notes)?", path)
        card = self.card(found[1]) if found else None
        if (method, path) == ("GET", "/issues"):
            wanted = query.get("iids[]", list(self.cards))
            state = query.get("state", [None])[0]
            return [
                card
                for key, card in self.cards.items()
                if key in wanted and state in (None, card["state"])
            ]
        if (method, path) == ("POST", "/issues"):
            self.fail("create")
            key = str(max(map(int, self.cards), default=0) + 1)
            labels = list(filter(None, fields.get("labels", "").split(",")))
            self.add(key, fields["title"], fields["description"], labels, "none")
            self.fail("created")  # It's there, but t3rig hears nothing of it.
            return self.cards[key]
        if (method, path) == ("GET", "/members/all"):
            return [{"id": 1, "access_level": 50}]
        if (method, path) == ("GET", "/events"):
            return [{"id": n["id"], "author_id": 1, "note": n} for n in reversed(self.notes)]
        if card and not found[2] and method == "GET":
            return card
        if card and found[2] and method == "GET":
            return [note for note in self.notes if note["noteable_iid"] == card["iid"]]
        if card and found[2] and method == "POST":
            return self.note(card, fields["body"])
        if card and not found[2] and method == "PUT":
            if fields.keys() & {"add_labels", "remove_labels"}:
                self.fail("labelling")
            if fields.get("state_event") == "close":
                card["state"] = "closed"
            card["description"] = fields.get("description", card["description"])
            gone, new = fields.get("remove_labels"), fields.get("add_labels")
            kept = [x for x in card["labels"] if x not in (gone, new)]
            card["labels"] = [new, *kept] if new else kept
            return card
        if path.startswith(("/labels", "/boards")):
            return self.glab_labels(method, path, fields)
        raise Refused(f"the stand-in for glab doesn't know {method} {path}")

    def glab_labels(self, method: str, path: str, fields: dict[str, str]) -> Any:
        self.fail("labels")
        if (method, path) == ("GET", "/labels"):
            return list(self.labels.values())
        if (method, path) == ("POST", "/labels"):
            if fields["name"] in self.labels:
                raise Refused("Label already exists")
            return self.labels.setdefault(
                fields["name"], {"id": self.next(), "description": None, **fields}
            )
        name = urllib.parse.unquote(path.removeprefix("/labels/"))
        if method == "PUT" and path.startswith("/labels/"):
            if name not in self.labels:
                raise Refused("404 Label Not Found")
            self.labels[name] |= fields
            return self.labels[name]
        if (method, path) == ("GET", "/boards"):
            return [self.board] if self.board else []
        if (method, path) == ("POST", "/boards"):
            self.board = {"id": self.next(), "lists": [], **fields}
            return self.board
        if self.board and (method, path) == ("POST", f"/boards/{self.board['id']}/lists"):
            label = next(x for x in self.labels.values() if str(x["id"]) == fields["label_id"])
            self.board["lists"].append({"label": label})
            return label
        raise Refused(f"the stand-in for glab doesn't know {method} {path}")

    def gh(self, method: str, path: str, query: dict[str, Any], fields: dict[str, str]) -> Any:
        path = path.removeprefix(f"repos/{REPO}")
        if path.startswith("/labels"):
            return self.glab_labels({"PATCH": "PUT"}.get(method, method), path, fields)
        if (found := self.gh_issues(method, path, query, fields)) is not None:
            return found
        if method != "GET":
            raise Refused(f"the stand-in for gh doesn't know {method} {path}")
        if path == "/collaborators":
            return [{"id": 1, "permissions": {"push": True}}]
        if path == "/pulls":
            head, state = query.get("head", [None])[0], query["state"][0]
            return [
                pull
                for pull in map(self.pull, self.pulls)
                if head in (None, f"example:{pull['head']['ref']}")
                and state in ("all", pull["state"])
            ]
        if found := re.fullmatch(r"/pulls/(\d+)", path):
            return self.pull(self.card_of(found[1]))
        if found := re.fullmatch(r"/(issues|pulls)/(\d+)/(comments|reviews)", path):
            where = {"issues": "pull", "pulls": "line"}[found[1]]
            where = "review" if found[3] == "reviews" else where
            return [r for r in self.remarks if (r["pull"], r["on"]) == (found[2], where)]
        if found := re.fullmatch(r"/commits/(\w+)/check-runs", path):
            ended = self.checks.get(found[1], "success")
            if ended == "none":
                return {"check_runs": []}
            status = "in_progress" if ended == "running" else "completed"
            return {"check_runs": [{"status": status, "conclusion": ended}]}
        if re.fullmatch(r"/commits/\w+/status", path):
            return {"statuses": []}
        if found := re.fullmatch(r"/compare/(.+)\.\.\.(\w+)", path):
            return {"behind_by": self.behind(found[2])}
        raise Refused(f"the stand-in for gh doesn't know {method} {path}")

    def gh_issues(
        self, method: str, path: str, query: dict[str, Any], fields: dict[str, str]
    ) -> Any:
        """The cards of a try-out whose board is on GitHub, or None if it's about something else."""
        if (method, path) == ("GET", "/issues"):
            pulls = [x | {"body": "", "labels": []} for x in map(self.pull, self.pulls)]
            rows = [self.issue(key) for key in self.cards] + [
                pull | {"pull_request": {"url": pull["html_url"]}} for pull in pulls
            ]
            state, newest_first = query["state"][0], query.get("direction") != ["asc"]
            rows = [row for row in rows if state in ("all", row["state"])]
            return sorted(rows, key=lambda row: row["number"], reverse=newest_first)
        if (method, path) == ("POST", "/issues"):
            self.fail("create")
            numbers = [*map(int, self.cards), *(pull["number"] for pull in self.pulls.values())]
            key, label = str(max(numbers, default=0) + 1), fields.get("labels[]")
            self.add(key, fields["title"], fields["body"], [label] if label else [], "none")
            self.fail("created")
            return self.issue(key)
        if (method, path) == ("GET", "/issues/comments"):
            return [self.issue_comment(note) for note in reversed(self.notes)]
        found = re.fullmatch(r"/issues/(\d+)(/comments)?", path)
        if not found or found[1] not in self.cards:
            return None
        card = self.card(found[1])
        if found[2] and method == "POST":
            return self.issue_comment(self.note(card, fields["body"]))
        if found[2]:
            notes = [note for note in self.notes if note["noteable_iid"] == card["iid"]]
            return [self.issue_comment(note) for note in notes]
        if method == "PATCH" and fields == {"state": "closed"}:
            card["state"] = "closed"
        return self.issue(found[1])

    def issue(self, key: str) -> dict[str, Any]:
        """A card as GitHub gives it."""
        card = self.cards[key]
        about = {"number": card["iid"], "title": card["title"], "body": card["description"]}
        about |= {"state": "closed" if card["state"] == "closed" else "open"}
        about["user"] = {"id": card.get("author", 1)}
        labels = [{"name": label} for label in card["labels"]]
        return about | {"html_url": card["web_url"], "labels": labels}

    def issue_comment(self, note: dict[str, Any]) -> dict[str, Any]:
        url = self.card(str(note["noteable_iid"]))["web_url"]
        about = {key: note[key] for key in ("id", "body", "created_at")} | {"user": {"id": 1}}
        return about | {"html_url": f"{url}#issuecomment-{note['id']}", "issue_url": url}

    def graphql(self, query: str) -> dict[str, Any]:
        """The two queries that list the pull requests, with only the fields they ask for."""
        if compared := re.findall(r'(\w+): compare\(headRef:"(\w+)"\)', query):
            return {"defaultBranchRef": {k: {"behindBy": self.behind(s)} for k, s in compared}}
        if "pullRequests(states:OPEN" not in query:
            raise Refused(f"the stand-in for gh doesn't know the query {query}")
        found = {"OPEN": [], "MERGED": [], "CLOSED": []}
        for key in self.pulls:
            pull = self.pull(key)
            state = "MERGED" if pull["merged_at"] else pull["state"].upper()
            found[state].append(self.described(pull, state))
        page = {"hasNextPage": False, "endCursor": None}
        return {
            "open": {"nodes": found["OPEN"], "pageInfo": page},
            "merged": {"nodes": found["MERGED"]},
            "closed": {"nodes": found["CLOSED"]},
        }

    def described(self, pull: dict[str, Any], state: str) -> dict[str, Any]:
        """A pull request as GraphQL gives it, where open comments block the merge."""
        ended = self.checks.get(pull["head"]["sha"], "success")
        running = ended == "running"
        check = {"status": "IN_PROGRESS" if running else "COMPLETED"}
        check["conclusion"] = None if running else ended.upper()
        nodes = [check | {"name": name} for name in CHECKS]
        contexts = {"nodes": nodes, "pageInfo": {"hasNextPage": False}}
        rollup = None if ended == "none" else {"contexts": contexts}
        threads = [{"isResolved": r["resolved"]} for r in self.lines(pull)]
        merging = pull["mergeable_state"].upper()
        if merging == "CLEAN" and (
            ended not in ("success", "none") or not all(t["isResolved"] for t in threads)
        ):
            merging = "BLOCKED"
        rule = {"parameters": {"requiredReviewThreadResolution": True}}
        return {
            "number": pull["number"],
            "title": pull["title"],
            "url": pull["html_url"],
            "state": state,
            "createdAt": pull["created_at"],
            "mergedAt": pull["merged_at"],
            "closedAt": pull["closed_at"],
            "headRefName": pull["head"]["ref"],
            "headRefOid": pull["head"]["sha"],
            "isCrossRepository": False,
            **(pull.get("size") or self.size(pull["head"]["sha"])),
            "mergeable": "MERGEABLE" if pull["mergeable"] else "CONFLICTING",
            "mergeStateStatus": merging,
            "isDraft": False,
            "reviewDecision": None,
            "baseRef": {"branchProtectionRule": None, "rules": {"nodes": [rule]}},
            "reviewThreads": {"nodes": threads},
            "commits": {"nodes": [{"commit": {"statusCheckRollup": rollup}}]},
        }

    def size(self, sha: str) -> dict[str, int]:
        """How much a commit changes, as GitHub counts it."""
        found = [
            x.split("\t")
            for x in git(self.remote, "diff", "--numstat", f"main...{sha}").splitlines()
        ]
        added, deleted = (sum(int(x[i]) for x in found if x[i] != "-") for i in (0, 1))
        return {"additions": added, "deletions": deleted, "changedFiles": len(found)}

    def lines(self, pull: dict[str, Any]) -> list[dict[str, Any]]:
        """The comments on a pull request's lines, each a thread of its own."""
        number = str(pull["number"])
        return [r for r in self.remarks if (r["pull"], r["on"]) == (number, "line")]

    def t3(self, args: list[str], stdin: str) -> Any:
        if args[:2] == ["thread", "show"]:
            thread, count = self.known(args[-1]), int(args[args.index("--messages") + 1])
            said = self.messages[thread["threadId"]]
            return {"thread": thread, "messages": said[-count:] if count else []}
        if args[:2] == ["thread", "send"]:
            self.fail("send")
            thread = self.known(args[2])
            if thread.get("archived"):
                raise Refused(f"Thread {args[2]} is no longer available.")
            if length(stdin) > MAX_MESSAGE:
                raise Refused(f'at most {MAX_MESSAGE} at ["message"]')
            run = f"run-{self.next()}"
            self.messages[args[2]].append({"role": "user", "text": stdin, "runId": run})
            if args[2] != "lead":  # It reads what it's told at once.
                thread.update(status="running", activeRunId=run, latestRunId=run)
            thread["settled"] = False
            return {}
        if args[:3] == ["auth", "pairing", "create"]:
            return {"credential": self.code("pairing")}
        raise Refused(f"the stand-in for t3 doesn't know {args}")

    def code(self, kind: str) -> str:
        code = f"{kind}-{secrets.token_hex(8)}"
        self.codes.add(code)
        return code

    def oauth(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """T3's side of `t3rig login`. A refusal repeats what it was sent, which t3rig mustn't."""
        if path == "/oauth/mcp/register":
            return {"client_id": "client"}
        code = body["decision"]["code"] if path == "/oauth/mcp/decision" else body["code"]
        self.fail("renewal")
        if code not in self.codes:
            raise Refused(f"unknown code {code}")
        self.codes.remove(code)
        if path == "/oauth/mcp/decision":
            answer = {"state": body["authorization"]["state"], "code": self.code("oauth")}
            to = body["authorization"]["redirect_uri"]
            return {"redirectTo": f"{to}?{urllib.parse.urlencode(answer)}"}
        token, lasts = f"token-{secrets.token_hex(8)}", SIGN_IN_HOURS * 3600
        self.tokens[token] = time.time() + lasts
        return {"access_token": token, "expires_in": lasts, "scope": "orchestration:operate"}

    def sign_in(self, hours: float, access: str, origin: str | None = None) -> str:
        """Sign t3rig in, without its own login, until this many hours from now."""
        path = self.folder / "config" / "t3rig" / "credentials.json"
        token, ends = f"token-{secrets.token_hex(8)}", time.time() + hours * 3600
        origin = origin or json.loads(path.read_text())["origin"]
        self.tokens = {token: ends}
        record = {"origin": origin, "access_token": token, "access": access, "expires_at": ends}
        new = path.with_suffix(".tryout")
        new.touch(mode=0o600)
        new.write_text(json.dumps(record))
        new.rename(path)
        return f"signed in to T3 at {access}, until {datetime.fromtimestamp(ends):%d %B %H:%M}"

    def mcp(self, request: dict[str, Any]) -> dict[str, Any]:
        if request["method"] != "tools/call":
            return {"id": request.get("id"), "result": {}}
        try:
            called = request["params"]
            result = {"structuredContent": self.tool(called["name"], called["arguments"])}
        except Refused as error:
            result = {"isError": True, "content": [{"text": str(error)}]}
        return {"id": request["id"], "result": result}

    def tool(self, name: str, asked: dict[str, Any]) -> dict[str, Any]:
        if name == "t3_project_list":
            return {"projects": [{"id": "project", "workspaceRoot": str(self.app)}]}
        if name == "t3_thread_launch":
            self.fail("launch")
            return self.launch(asked)
        if name == "t3_thread_interrupt":
            self.known(asked["threadId"]).update(status="interrupted", activeRunId=None)
            return {}
        if name == "t3_thread_organize" and asked["action"] in ("archive", "settle"):
            self.known(asked["threadId"])[asked["action"].rstrip("e") + "ed"] = True
            return {}
        raise Refused(f"the stand-in for T3 doesn't know {name} {asked}")

    def launch(self, asked: dict[str, Any]) -> dict[str, Any]:
        wanted = asked.get("modelSelection", {})
        if wanted and not wanted["model"].startswith(("claude-", "gpt-")):
            raise Refused(
                f"Model {wanted['model']} is not advertised by provider {wanted['instanceId']}."
            )
        place, folder = asked.get("workspaceStrategy") or {}, str(self.app)
        if place.get("type") == "existing_worktree":
            folder = place["worktreePath"]
        elif place:
            folder = str(self.folder / "worktrees" / place["branch"])
            if place["startFromOrigin"]:
                # Without the stand-in for git: it would ask this server, which is busy here.
                git(self.app, "fetch", "-q", "--upload-pack", "git-upload-pack", "origin")
            git(self.app, "worktree", "add", "-q", "-b", place["branch"], folder, place["baseRef"])
        model = asked.get("modelSelection", {})
        thread = self.thread(
            f"T{len(self.threads)}",
            title=asked["title"],
            worktreePath=folder,
            runtimeMode=asked["runtimeMode"],
            providerInstanceId=model.get("instanceId", "claudeAgent"),
            model=model.get("model", "default"),
        )
        options = [{"id": k, "value": v} for k, v in model.get("options", {}).items()]
        return {"threadId": thread["threadId"], "modelSelection": {"options": options}}

    # Looking things up.

    def thread(self, key: str, **fields: Any) -> dict[str, Any]:
        found = {"threadId": key, "link": f"http://t3.invalid/{key}", "status": "idle", **fields}
        self.threads[key], self.messages[key] = found, []
        return found

    def known(self, thread: str) -> dict[str, Any]:
        if thread not in self.threads:
            raise Refused(f"Thread {thread} is no longer available.")
        return self.threads[thread]

    def card(self, key: str) -> dict[str, Any]:
        if key not in self.cards:
            raise Refused(f"there's no card {key}")
        return self.cards[key]

    def note(self, card: dict[str, Any], body: str) -> dict[str, Any]:
        note = {"id": self.next(), "body": body, "author": {"id": 1, "name": "The operator"}}
        note["created_at"] = datetime.now(UTC).isoformat()
        note |= {"noteable_type": "Issue", "noteable_iid": card["iid"]}
        self.notes.append(note)
        return note

    def columns(self) -> list[str]:
        return list(load(self.app / "tasks.yaml").tracker.states.values())

    def of(self, key: str) -> list[dict[str, Any]]:
        """The threads of a card's steps, oldest first."""
        return [t for t in self.threads.values() if f" #{key} " in t["title"]]

    def working(self, key: str) -> dict[str, Any]:
        """The thread at work with this id, or for this card."""
        threads = [self.threads[key]] if key in self.threads else self.of(key)
        busy = [thread for thread in threads if is_busy(thread)]
        if not busy:
            raise Refused(f"card {key} has no step at work; {self.where(key)}")
        return busy[-1]

    def card_of(self, number: str) -> str:
        for key, pull in self.pulls.items():
            if str(pull["number"]) == number:
                return key
        raise Refused(f"there's no pull request {number}")

    def head(self, key: str) -> str:
        """The newest commit of a pull request's branch on the remote, however it got there."""
        return git(self.remote, "rev-parse", f"refs/heads/{self.pulls[key]['branch']}")

    def behind(self, sha: str) -> int:
        return int(git(self.remote, "rev-list", "--count", f"{sha}..main"))

    def merged(self, sha: str) -> str | None:
        """The files of `main` with this commit merged, or None if they conflict."""
        try:
            return git(self.remote, "merge-tree", "--write-tree", "main", sha)
        except Refused:
            return None

    def pull(self, key: str) -> dict[str, Any]:
        """A pull request as GitHub gives it, for a repository where branches must be up to date
        with `main`, as this one's."""
        pull, here = self.pulls[key], {"id": 1, "default_branch": "main"}
        sha, state = pull.get("sha") or self.head(key), "clean"
        if pull["state"] == "open":
            state = "behind" if self.behind(sha) else state
            state = state if self.merged(sha) else "dirty"
        return pull | {
            "head": {"ref": pull["branch"], "sha": sha, "repo": here},
            "base": {"repo": here},
            "mergeable": state != "dirty",
            "mergeable_state": state,
        }

    # What the tester does, as the operator or an agent. Each returns what to print.

    def add(self, card: str, title: str, body: str, label: list[str], column: str | None) -> str:
        if not card.isdigit() or card in self.cards:
            raise Refused(f"{card} isn't a new card's number")
        fields = {"title": title or f"Card {card}", "description": body, "labels": label}
        on_github = load(self.app / "tasks.yaml").tracker.kind == "github"
        url = f"https://gitlab.invalid/{REPO}/-/work_items/{card}"
        url = f"https://github.invalid/{REPO}/issues/{card}" if on_github else url
        self.cards[card] = {"iid": int(card), "web_url": url, "state": "opened", **fields}
        return self.move(card, column or self.columns()[0])

    def move(self, card: str, column: str) -> str:
        found, columns = self.card(card), self.columns()
        if column not in (*columns, "none"):
            raise Refused(f"there's no column {column}; use {', '.join(columns)} or none")
        labels = [x for x in found["labels"] if x not in columns]
        found["labels"] = labels if column == "none" else [column, *labels]
        return self.where(card)

    def label(self, card: str, label: str, remove: bool) -> str:
        found = self.card(card)
        kept = [x for x in found["labels"] if x != label]
        found["labels"] = kept if remove else [*kept, label]
        return f"card {card} has the labels {', '.join(found['labels']) or 'none'}"

    def list_labels(self) -> str:
        found = [f"{x['name']} {x['color']} {x['description'] or ''}" for x in self.labels.values()]
        return "\n".join(x.strip() for x in found) or "there are no labels"

    def comment(self, card: str, text: str, on: str) -> str:
        found = self.card(card)
        if on == "card":
            self.note(found, text)
            return f"commented on card {card}"
        if card not in self.pulls:
            raise Refused(f"card {card} has no pull request yet")
        pull, key = self.pulls[card], self.next()
        self.remarks.append(
            {
                "id": key,
                "on": on,
                "pull": str(pull["number"]),
                "body": text,
                "user": {"id": 1},
                "html_url": f"{pull['html_url']}#{key}",
                "created_at": datetime.now(UTC).isoformat(),
                "state": "COMMENTED",
                "resolved": False,
            }
        )
        return f"commented on {pull['html_url']}"

    def push(
        self,
        card: str,
        file: str | None,
        text: str | None,
        version: str | None = None,
        broken: str | None = None,
    ) -> str:
        """What a builder does: commit in the card's worktree, push, and open the pull request."""
        threads = self.of(card)
        if not threads:
            raise Refused(f"card {card} has no worktree yet")
        tree, count = Path(threads[-1]["worktreePath"]), self.next()
        if version:
            put_version(tree, version, broken)
        path = tree / (file or f"card-{card}.txt")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{text or f'Change {count}'}\n")
        git(tree, "add", "-A")
        git(tree, "commit", "-q", "--allow-empty", "-m", f"Change {count}")
        git(tree, "push", "-q", "origin", f"HEAD:issue-{card}")
        url = self.open(card, f"issue-{card}", 500 + int(card), self.card(card)["title"])
        return f"pushed {self.head(card)[:7]} to {url}"

    def open(self, key: str, branch: str, number: int, title: str) -> str:
        url = f"https://github.invalid/{REPO}/pull/{number}"
        new = {"number": number, "state": "open", "html_url": url}
        new |= {"merged_at": None, "closed_at": None}
        new |= {"branch": branch, "title": title, "created_at": datetime.now(UTC).isoformat()}
        self.pulls.setdefault(key, new)
        return url

    def pull_without_card(self, branch: str, title: str) -> str:
        """What the lead does for a simple change. Its branch stands for the card elsewhere."""
        if branch in self.pulls or branch.isdigit() or branch.startswith("issue-"):
            raise Refused(f"{branch} can't be the branch of a new pull request without a card")
        author = ("-c", "user.name=Try-out", "-c", "user.email=tryout@example.invalid")
        commit = ("commit-tree", "main^{tree}", "-p", "main", "-m", title or branch)
        git(self.remote, "update-ref", f"refs/heads/{branch}", git(self.remote, *author, *commit))
        return f"opened {self.open(branch, branch, 900 + self.next(), title or branch)}"

    def resolve(self, card: str) -> str:
        if card not in self.pulls:
            raise Refused(f"card {card} has no pull request yet")
        for remark in self.lines(self.pulls[card]):
            remark["resolved"] = True
        return f"resolved the comments on {self.pulls[card]['html_url']}"

    def end(self, card: str, reply: str, line: str, status: str) -> str:
        thread = self.working(card)
        run = thread["activeRunId"]
        text = f"{reply}\n{line}".strip()
        self.messages[thread["threadId"]].append({"role": "assistant", "text": text, "runId": run})
        ended = datetime.now(UTC).isoformat()
        thread.update(status=status, activeRunId=None, updatedAt=ended)
        return f"ended {thread['title']}"

    def say(self, card: str, text: str) -> str:
        """What the operator types in the thread of a card's newest step, or in this thread."""
        threads = [self.threads[card]] if card in self.threads else self.of(card)
        if not threads:
            raise Refused(f"card {card} has no thread yet")
        self.t3(["thread", "send", threads[-1]["threadId"]], text)
        return f"said in {threads[-1]['title']}"

    def end_checks(self, card: str, result: str) -> str:
        sha = self.pull(card)["head"]["sha"] if card in self.pulls else None
        if not sha:
            raise Refused(f"card {card} has no pull request yet")
        self.checks[sha] = result
        return f"the checks on {sha[:7]}: {result}"

    def merge(self, card: str) -> str:
        """As GitHub does it: only if it's up to date, without conflicts and with its checks."""
        pull = self.pull(card) if card in self.pulls else {"state": "missing"}
        if pull["state"] != "open":
            raise Refused(f"the pull request of card {card} is {pull['state']}")
        sha, state = pull["head"]["sha"], pull["mergeable_state"]
        checks = self.checks.get(sha, "success")
        if state != "clean" or checks not in ("success", "none"):
            raise Refused(f"it can't be merged: it's {state}, and its checks: {checks}")
        if not all(remark["resolved"] for remark in self.lines(pull)):
            raise Refused("it can't be merged: it has open comments on its lines")
        author = ("-c", "user.name=Try-out", "-c", "user.email=tryout@example.invalid")
        words = ("-p", "main", "-p", sha, "-m", f"Merge {pull['branch']}")
        commit = git(self.remote, *author, "commit-tree", self.merged(sha), *words)
        at = datetime.now(UTC).isoformat()
        size = self.size(sha)  # It keeps the one it had.
        git(self.remote, "update-ref", "refs/heads/main", commit)
        self.pulls[card].update(state="closed", merged_at=at, closed_at=at, sha=sha, size=size)
        return f"merged {pull['html_url']}"

    def close(self, card: str, pull: bool) -> str:
        """As a person does it: the card, or its pull request without merging."""
        if not pull:
            self.card(card)["state"] = "closed"
            return self.where(card)
        if card not in self.pulls or self.pulls[card]["state"] != "open":
            raise Refused(f"card {card} has no open pull request")
        at = datetime.now(UTC).isoformat()
        self.pulls[card].update(state="closed", closed_at=at, sha=self.head(card))
        return f"closed {self.pulls[card]['html_url']} without merging"

    def reopen(self, card: str) -> str:
        self.card(card)["state"] = "opened"
        return self.where(card)

    def fail_next(self, what: str, times: int) -> str:
        self.failing[what] = times
        return f"the next {times} of {what} will fail"

    def hang_next(self, what: str, times: int) -> str:
        self.hanging[what] = times
        return f"the next {times} of {what} will hang"

    def place(self, card: str) -> dict[str, Any]:
        found = self.card(card)
        columns = [x for x in found["labels"] if x in self.columns()] or ["no column"]
        steps = [t["title"].split()[2] for t in self.of(card) if is_busy(t)]
        return {"state": found["state"], "columns": columns, "steps": steps}

    def where(self, card: str) -> str:
        if card not in self.cards:
            return f"{card} isn't a card"
        place = self.place(card)
        at = " and ".join(place["columns"])
        at += "".join(f", {step} is at work" for step in place["steps"])
        return f"card {card} is in {at}" + (", closed" if place["state"] == "closed" else "")

    def show(self, card: str | None, full: bool) -> str:
        def said(who: str, text: str) -> str:
            text = text if full or len(text) <= 300 else f"{text[:300]}… (--full shows the rest)"
            return f"  {who}: " + text.replace("\n", "\n      ")

        lines = []
        for key in [card] if card else self.cards:
            found = self.card(key)
            state = ["closed"] if found["state"] == "closed" else []
            lines.append(f"card {key}: {found['title']} [{', '.join(state + found['labels'])}]")
            lines.append(said("description", found["description"]))
            notes = [n for n in self.notes if n["noteable_iid"] == found["iid"]]
            lines += [said("comment", note["body"]) for note in notes]
            if key in self.pulls:
                pull = self.pull(key)
                state = "merged" if pull["merged_at"] else pull["mergeable_state"]
                lines.append(f"  pull request: {pull['html_url']} [{state}]")
                number = str(pull["number"])
                remarks = [r for r in self.remarks if r["pull"] == number]
                lines += [said(f"  on its {r['on']}", r["body"]) for r in remarks]
        for thread in self.of(card) if card else self.threads.values():
            marks = [thread["status"], *(x for x in ("settled", "archived") if thread.get(x))]
            lines.append(f"{thread['threadId']}: {thread['title']} [{', '.join(marks)}]")
            lines += [f"  in {thread['worktreePath']}"] if "worktreePath" in thread else []
            for message in self.messages[thread["threadId"]]:
                who = "sent" if message["role"] == "user" else "replied"
                lines.append(said(who, message["text"]))
        return "\n".join(lines)


def answer_t3(
    stand_ins: StandIns, path: str, body: dict[str, Any], token: str
) -> tuple[int, dict[str, Any]]:
    """What T3's own addresses reply, with the HTTP status."""
    if path == "/mcp":
        if stand_ins.tokens.get(token, 0) <= time.time():
            return 401, {"error": "invalid_token"}
        return 200, stand_ins.mcp(body)
    try:
        return 200, stand_ins.oauth(path, body)
    except Refused as error:
        return 400, {"error": "invalid_grant", "message": f"{error}: {json.dumps(body)}"}


def answer(stand_ins: StandIns, path: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        if path == "/program":
            return {"result": stand_ins.program(**body)}
        return {"result": getattr(stand_ins, body.pop("do"))(**body)}
    except Hangs:
        return {"hangs": True}
    except (Refused, TaskError) as error:
        return {"error": str(error)}
    except Exception as error:  # A mistake here, which mustn't leave anyone waiting.
        return {"error": f"the stand-ins failed: {error!r}"}


def reserve(port: int | None) -> socket.socket:
    """Take this port, or a free one, without listening on it. While this socket is open, the system
    gives the port to no program that asks for a free one, and to no outgoing connection. t3rig can
    still listen on it, since both sockets have SO_REUSEADDR."""
    held = socket.socket()
    try:
        held.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        held.bind(("127.0.0.1", port or 0))
    except BaseException:
        held.close()
        raise
    return held


def serve(folder: Path) -> None:
    """Runs until the try-out ends, and so keeps the socket from `start` with the page's port."""
    stand_ins, lock = StandIns(folder), threading.Lock()

    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = 30

        def do_POST(self) -> None:
            text = self.rfile.read(int(self.headers["content-length"])).decode()
            if self.path == "/oauth/mcp/token":
                body = dict(urllib.parse.parse_qsl(text))
            else:
                body = json.loads(text)
            token = self.headers.get("authorization", "").removeprefix("Bearer ")
            with lock:
                if self.path.startswith(("/mcp", "/oauth/")):
                    status, reply = answer_t3(stand_ins, self.path, body, token)
                else:
                    status, reply = 200, answer(stand_ins, self.path, body)
            said = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    written = folder / "stand-ins.tmp"
    written.write_text(str(server.server_port))
    written.rename(folder / "stand-ins.port")
    time.sleep(LIFE_SECONDS)
    kill(folder)


# --- The commands.


def place(name: str) -> Path:
    """A try-out's folder, which may not exist yet."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise Refused("names have only small letters, digits and hyphens")
    default = Path(tempfile.gettempdir()) / f"t3rig-tryouts-{os.getuid()}"
    folder = Path(os.environ.get("T3RIG_TRYOUTS") or default).resolve() / name
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    real = (state / "t3rig").resolve()
    if folder.is_relative_to(real) or real.is_relative_to(folder):
        raise Refused(f"{folder} would be in t3rig's real state folder")
    return folder


def existing(name: str) -> Path:
    folder = place(name)
    if not (folder / "page.port").exists():
        raise Refused(f"there's no try-out {name} in {folder.parent}")
    return folder


def environment(folder: Path) -> dict[str, str]:
    """For t3rig and all it starts: nothing in it leads to the real programs' accounts, to t3rig's
    real state or to the T3 thread this runs in."""
    ours = ("T3", "XDG_", "DBUS_", "GIT_", "GITLAB_", "GLAB_", "GH_", "GITHUB_")
    kept = {key: value for key, value in os.environ.items() if not key.startswith(ours)}
    return kept | {
        "PATH": f"{folder / 'bin'}:{os.environ['PATH']}",
        "HOME": str(folder / "home"),
        "XDG_STATE_HOME": str(folder / "state"),
        "XDG_CONFIG_HOME": str(folder / "config"),
        "T3CODE_HOME": str(folder / "home" / ".t3"),
        MARK: str(folder),
    }


def program(folder: Path) -> tuple[list[str], dict[str, str]]:
    """The t3rig of this try-out with its environment: this checkout's, or the one in `app`."""
    source = folder / "app" / "src"
    if not source.exists():
        return [str(Path(sys.executable).parent / "t3rig")], environment(folder)
    own = {"PYTHONPATH": str(source), "PYTHONDONTWRITEBYTECODE": "1"}
    return [sys.executable, "-m", "t3rig"], environment(folder) | own


def processes(folder: Path) -> list[int]:
    """Every running process of this try-out, by the mark in its environment."""
    found, mark = [], f"{MARK}={folder}".encode()
    for path in Path("/proc").glob("[0-9]*/environ"):
        try:
            if mark in path.read_bytes().split(b"\0") and int(path.parent.name) != os.getpid():
                found.append(int(path.parent.name))
        except OSError:
            continue  # It ended, or is someone else's.
    return found


def send(pid: int, sent: signal.Signals) -> None:
    try:
        os.kill(pid, sent)
    except ProcessLookupError:
        pass


def kill(folder: Path) -> None:
    def none_left() -> bool:
        found = processes(folder)
        for pid in found:
            send(pid, signal.SIGKILL)
        return not found

    if not until(none_left, STOP_SECONDS):
        raise Refused(f"these processes don't end: {processes(folder)}")


def ask(folder: Path, do: str, **fields: Any) -> Any:
    port = (folder / "stand-ins.port").read_text()
    body = json.dumps({"do": do, **fields}).encode()
    try:
        url = f"http://127.0.0.1:{port}/do"
        with urllib.request.urlopen(url, body, timeout=COMMAND_SECONDS) as reply:
            said = json.load(reply)
    except OSError as error:
        raise Refused(
            f"the stand-ins aren't running ({error}); see {folder / 'stand-ins.log'}, then stop "
            "and start again"
        ) from error
    if "error" in said:
        raise Refused(said["error"])
    return said["result"]


def check_tasks(tasks: Path, folder: Path | None = None) -> None:
    """Refuse a tasks.yaml that's for anything but the stand-ins, such as this repository's."""
    project = load(tasks)
    code = project.code
    known = (f"gitlab.com/{REPO}", f"github.com/{REPO}")
    if repo_address(project.tracker) not in known or not code or repo_address(code) != known[1]:
        raise Refused(
            f"{tasks} isn't for a try-out: `tracker` must be gitlab or github {REPO}, and `code` "
            f"github {REPO}, the only ones the stand-ins know"
        )
    if folder and project.cwd != folder / "app":
        raise Refused(f"{tasks}: `cwd` must stay in the try-out's own folder")


def log_end(path: Path) -> str:
    return "\n".join(path.read_text(errors="replace").splitlines()[-10:]) if path.exists() else ""


def start(
    name: str, tasks: Path | None, port: int | None, itself: str | None, no_lead: bool
) -> str:
    folder = place(name)
    if port == REAL_PORT:
        raise Refused(f"port {REAL_PORT} is the real t3rig's")
    if tasks:
        check_tasks(tasks)
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        raise Refused(f"there's already a try-out {name}; stop it or take another name") from None
    try:
        held = reserve(port)
        port = held.getsockname()[1]
        app, bin_ = folder / "app", folder / "bin"
        for new in (bin_, folder / "home", folder / "config" / "t3rig"):
            new.mkdir(parents=True)
        (folder / "page.port").write_text(str(port))
        git(folder, "init", "-q", "--bare", "-b", "main", "remote.git")
        git(folder, "clone", "-q", "remote.git", "app")
        git(app, "config", "user.name", "Try-out")
        git(app, "config", "user.email", "tryout@example.invalid")
        text = tasks.read_text() if tasks else TASKS
        if itself:
            put_version(app, itself)
            (app / ".gitignore").write_text("__pycache__/\n")
            if not tasks:
                text = re.sub("^go_live: .*\n", ITSELF, text, flags=re.MULTILINE)
        (app / "tasks.yaml").write_text(text)
        (app / "AGENTS.md").write_text("The rules of the try-out's project.\n")
        git(app, "checkout", "-q", "-B", "main")
        git(app, "add", "-A")
        git(app, "commit", "-qm", "Start")
        git(app, "push", "-q", "-u", "origin", "main")
        git(app, "remote", "set-head", "origin", "main")
        env, log = environment(folder), folder / "stand-ins.log"
        with log.open("w") as out, held:  # From here on, the stand-ins hold the port.
            subprocess.Popen(
                [sys.executable, __file__, "serve", str(folder)],
                pass_fds=[held.fileno()],
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=out,
                start_new_session=True,
            )
        if not until((folder / "stand-ins.port").exists, START_SECONDS):
            raise Refused(f"the stand-ins didn't start: {log_end(log)}")
        server = int((folder / "stand-ins.port").read_text())
        git(app, "config", "remote.origin.uploadpack", f"'{bin_ / 'upload-pack'}'")
        for program in ("glab", "gh", "t3", "git"):
            path = bin_ / ("upload-pack" if program == "git" else program)
            fields = {"name": program, "port": server, "life": LIFE_SECONDS}
            path.write_text(PROGRAM.format(python=sys.executable, **fields))
            path.chmod(0o755)
        for name_ in ("systemctl", "systemd-run"):
            fields = {"python": sys.executable, "file": Path(__file__).resolve()}
            (bin_ / name_).write_text(SYSTEM.format(name=name_, folder=folder, **fields))
            (bin_ / name_).chmod(0o755)
        (bin_ / "uv").write_text(UV.format(python=sys.executable, source=app / "src"))
        (bin_ / "uv").chmod(0o755)
        origin = f"http://127.0.0.1:{server}"
        userdata = Path(env["T3CODE_HOME"]) / "userdata"
        userdata.mkdir(parents=True)
        (userdata / "server-runtime.json").write_text(json.dumps({"origin": origin}))
        ask(folder, "sign_in", hours=SIGN_IN_HOURS, access="auto", origin=origin)
        said, code = ("", 0) if no_lead else t3rig(folder, ["lead"])
        if code:
            raise Refused(said)
    except BaseException:
        remove(folder)
        raise
    return f"Started {name} in {folder}\nIts checkout: {app}\nIts page's port: {port}"


def remove(folder: Path) -> None:
    kill(folder)
    shutil.rmtree(folder)


def t3rig(folder: Path, args: list[str]) -> tuple[str, int]:
    """Run the real command in the try-out's checkout. `run` without `--once` stays running. What's
    typed into this program goes on to those that read it. What only the lead
    may do runs in its thread."""
    port, own = (folder / "page.port").read_text(), folder / "app" / "tasks.yaml"
    if args[:1] == ["run"]:
        args = ["run", "--port", port, "--interval", "1", *args[1:]]
    wanted = build_parser().parse_args(args)
    # Signing in has no project, and `environment` leads it to the stand-in for T3.
    if wanted.command != "login" and (folder / "app" / wanted.project).resolve() != own:
        raise Refused(f"a try-out works only with its own tasks.yaml, {own}")
    if wanted.command == "run" and wanted.port == REAL_PORT:
        raise Refused(f"port {REAL_PORT} is the real t3rig's")
    check_tasks(own, folder)
    stays = wanted.command == "run" and not wanted.once
    log, typed = folder / ("t3rig.log" if stays else "command.log"), folder / "typed.txt"
    given = ""
    if wanted.command == "answer" and wanted.accept:
        given = typed_beside()
    elif wanted.command in ("ask", "pass-on", "answer") and not sys.stdin.isatty():
        given = sys.stdin.read()
    typed.write_text(given)
    command, env = program(folder)
    if wanted.command in ("lead", "ask", "withdraw", "decide"):
        env |= {"T3CODE_THREAD_ID": "lead"}
    began = log.stat().st_size if stays and log.exists() else 0
    with log.open("a" if stays else "w") as out, typed.open() as stdin:
        process = subprocess.Popen(
            [*command, *args],
            cwd=folder / "app",
            env=env,
            stdin=stdin,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,  # Ctrl-C or the end of the tester's shell doesn't stop it.
        )

    def said() -> str:
        return log.read_bytes()[began:].decode(errors="replace").strip()

    if stays:
        ready = "Pages: " if not wanted.no_page else None

        def up() -> bool:
            running = runner(folder) == process.pid
            return process.poll() is not None or (running and (not ready or ready in said()))

        if not until(up, START_SECONDS) or process.poll() is not None:
            send(process.pid, signal.SIGKILL)
            process.wait(STOP_SECONDS)
            return said(), process.returncode or 1
        return f"{said()}\nt3rig runs, and polls every {wanted.interval} s. Its log: {log}", 0
    try:
        return "", process.wait(COMMAND_SECONDS)
    except subprocess.TimeoutExpired:
        raise Refused(f"t3rig didn't end in {COMMAND_SECONDS} s: {said()}") from None
    finally:
        if process.poll() is None:
            send(process.pid, signal.SIGKILL)
            process.wait(STOP_SECONDS)


def runner(folder: Path) -> int | None:
    """The process that holds t3rig's lock: the one that works the board."""
    for lock in (folder / "state" / "t3rig").glob("*.lock"):
        found = re.fullmatch(r"pid (\d+)", lock.read_text())
        if found and int(found[1]) in processes(folder):
            return int(found[1])
    return None


# systemd, for a t3rig that updates itself.


def unit(folder: Path) -> None:
    """t3rig as systemd runs it as a service: started again after a crash, until it's stopped."""
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    port = (folder / "page.port").read_text()
    while not stopping.is_set():
        command, env = program(folder)
        with (folder / "t3rig.log").open("a") as out:
            process = subprocess.Popen(
                [*command, "run", "--port", port, "--interval", "1"],
                cwd=folder / "app",
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
            )
        while process.poll() is None and not stopping.wait(0.05):
            pass
        if stopping.is_set():
            process.terminate()
            process.wait(STOP_SECONDS)
        elif process.returncode in (0, 128 + signal.SIGTERM, -signal.SIGTERM):
            return
        stopping.wait(RESTART_SECONDS)


def service(folder: Path, what: str) -> str:
    """What `systemctl` does. As the real one, it doesn't wait for a start to work."""
    file = folder / "unit.pid"

    def running() -> int | None:
        pid = int(file.read_text()) if file.exists() else None
        return pid if pid in processes(folder) else None

    if what in ("stop", "restart") and (pid := running()):
        send(pid, signal.SIGTERM)
        if not until(lambda: running() is None, STOP_SECONDS):
            raise Refused(f"the service didn't stop in {STOP_SECONDS} s")
    if what in ("start", "restart") and not running():
        file.write_text(str(detached(folder, [sys.executable, __file__, "unit", str(folder)])))
    return f"the service {'runs' if running() else 'is stopped'}. Its log: {folder / 't3rig.log'}"


def detached(folder: Path, command: list[str], env: dict[str, str] | None = None) -> int:
    with (folder / "system.log").open("a") as out:
        process = subprocess.Popen(
            command,
            cwd=folder / "app",
            env=env or environment(folder),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=out,
            start_new_session=True,
        )
    return process.pid


def system(name: str, folder: Path, args: list[str]) -> str:
    """`systemctl` and `systemd-run`, as t3rig.update calls them."""
    if name == "systemctl":
        if args[:1] != ["--user"] or args[2:] != [SERVICE] or args[1] not in SERVICE_VERBS:
            raise Refused(f"the stand-in for systemctl doesn't know {args}")
        return service(folder, args[1])
    command = args[next(i for i, x in enumerate(args) if not x.startswith("--")) :]
    if command[1:4] != ["-m", "t3rig.update", "run"]:
        raise Refused(f"the stand-in for systemd-run doesn't know {args}")
    source, wait = folder / "app" / "src" / "t3rig", HELPER_SECONDS
    if (source / "cli.py").read_text() == NEVER_STARTS:
        wait = BROKEN_SECONDS["starting"]
    elif NEVER_POLLS in (source / "work" / "scheduler.py").read_text():
        wait = BROKEN_SECONDS["polling"]
    detached(folder, [*command, f"--wait={wait}"], program(folder)[1])
    return "started"


FAILING = ("glab", "labels", "labelling", "create", "created", "gh", "git", "t3", "send")
FAILING += ("launch", "renewal")
SERVICE_VERBS = ("start", "stop", "restart")


def halt(folder: Path, hard: bool) -> str:
    pid = runner(folder)
    if pid is None:
        raise Refused("t3rig isn't running")
    send(pid, signal.SIGKILL if hard else signal.SIGTERM)
    if not until(lambda: pid not in processes(folder), STOP_SECONDS):
        raise Refused(f"t3rig didn't stop in {STOP_SECONDS} s; --hard kills it")
    return "t3rig was killed" if hard else "t3rig stopped"


def wait(folder: Path, card: str, what: str, limit: float) -> str:
    def there() -> bool:
        now = ask(folder, "place", card=card)
        return what.casefold() in [x.casefold() for x in (now["state"], *now["columns"])] + [
            step.casefold() for step in now["steps"]
        ]

    if not until(there, limit):
        found = ask(folder, "where", card=card)
        log = log_end(folder / "t3rig.log")
        raise Refused(f"after {limit:g} s, {found}, not at {what}. t3rig's log ends with:\n{log}")
    return ask(folder, "where", card=card)


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="tryout.py", description=__doc__.partition("\n")[0])
    commands = top.add_subparsers(dest="command", required=True)

    def add(name: str, text: str, *arguments: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        for argument in ("name", *arguments):
            command.add_argument(argument)
        return command

    new = add("start", "Start a throwaway project with its stand-ins.")
    new.add_argument(
        "--tasks", type=Path, help="its tasks.yaml, for example/app (default: a small one)"
    )
    new.add_argument("--no-lead", action="store_true", help="no T3 thread leads its project")
    new.add_argument("--port", type=int, help="its page's port (default: a free one)")
    new.add_argument(
        "--itself",
        metavar="VERSION",
        help="its project is t3rig, at this commit, or . for this checkout: `service` runs that",
    )
    system = add("service", "Start or stop its t3rig as a service, which can update itself.")
    system.add_argument("what", choices=(*SERVICE_VERBS, "status"))
    run = add("t3rig", "Run a t3rig command in it. `run` without --once stays running.")
    run.add_argument("args", nargs=argparse.REMAINDER)
    stop = add("halt", "Stop the t3rig that runs in it, but not the try-out.")
    stop.add_argument("--hard", action="store_true", help="kill it, as a crash would")
    card = add("add", "Add a card.", "card")
    card.add_argument("--title", default="")
    card.add_argument("--body", default="Please do it.")
    card.add_argument("--label", action="append", default=[], help="such as workflow::build")
    card.add_argument("--column", help="default: Ready's")
    add("move", "Move a card to a column, or to none.", "card", "column")
    label = add("label", "Add a label, such as a second column's.", "card", "label")
    label.add_argument("--remove", action="store_true", help="take it off instead")
    add("labels", "List the labels there are, with their colors and descriptions.")
    said = add("comment", "Comment as the operator. Sign with a 🤖 line to be an agent.", "card")
    said.add_argument("text")
    said.add_argument("--on", choices=("card", "pull", "line", "review"), default="card")
    push = add("push", "As the builder: commit, push and open the pull request.", "card")
    push.add_argument("--file", help="the file to write (default: card-<card>.txt)")
    push.add_argument("--text", help="what to write in it (default: something new)")
    push.add_argument("--version", help="also t3rig's code, for --itself: a commit, or .")
    broken = "that version fails at this (default: polling)"
    ways = ("polling", "starting")
    push.add_argument("--broken", nargs="?", const="polling", choices=ways, help=broken)
    pull = add("pull", "As the lead: open a pull request without a card.", "branch")
    pull.add_argument("--title", default="", help="default: the branch")
    typed = add("say", "As the operator: type in the T3 thread of a card's newest step.", "card")
    typed.add_argument("text")
    add("resolve", "Resolve the comments on the lines of a card's pull request.", "card")
    end = add("end", "End the step at work on a card, or in a thread, with this reply.", "card")
    end.add_argument("reply")
    end.add_argument("--line", default="T3RIG DONE", help='the last line; "" for questions')
    end.add_argument("--status", choices=("completed", "failed", "interrupted"))
    end.set_defaults(status="completed")
    checks = add("checks", "Set how the checks on a pull request's newest commit ended.", "card")
    checks.add_argument("result", choices=("success", "failure", "running", "none"))
    add("merge", "Merge the pull request of a card, or of a branch without one.", "card")
    close = add("close", "Close a card, as a person would.", "card")
    close.add_argument("--pull", action="store_true", help="its pull request instead")
    add("reopen", "Open a closed card again, in the column it was in.", "card")
    fail = add("fail", "Let the next calls fail.")
    fail.add_argument("what", choices=FAILING)
    fail.add_argument("times", type=int, nargs="?", default=1)
    hang = add("hang", "Let the next calls hang: they never answer.")
    hang.add_argument("what", choices=("glab", "gh", "git", "t3", "move"))
    hang.add_argument("times", type=int, nargs="?", default=1)
    signed = add("sign-in", "Sign t3rig in to T3 anew, to set when that ends.")
    signed.add_argument("hours", type=float, help="from now; below 0, it has ended")
    signed.add_argument("--access", choices=ACCESS_LEVELS, default="auto")
    until_ = add("wait", "Wait until a card is in a column or `closed`, or a task works.", "card")
    until_.add_argument("what")
    until_.add_argument("--limit", type=float, default=30, help="seconds (default: 30)")
    show = add("show", "Show the cards, comments, threads and what was sent to them.")
    show.add_argument("card", nargs="?")
    show.add_argument("--full", action="store_true", help="don't shorten long texts")
    add("stop", "Stop all of it and remove its folder.")
    return top


def carry_out(command: str, name: str, **args: Any) -> tuple[str, int]:
    if command == "start":
        return start(name, **args), 0
    folder = existing(name)
    if command == "stop":
        remove(folder)
        return f"Stopped and removed {folder}", 0
    if command == "t3rig":
        said, code = t3rig(folder, args["args"])
        return said or (folder / "command.log").read_text().strip(), code
    own = {"halt": halt, "wait": wait, "service": service}
    if command in own:
        return own[command](folder, **args), 0
    does = {
        "pull": "pull_without_card",
        "checks": "end_checks",
        "fail": "fail_next",
        "hang": "hang_next",
        "labels": "list_labels",
        "sign-in": "sign_in",
    }
    return ask(folder, does.get(command, command), **args), 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["serve"]:  # Started by `start`.
        serve(Path(argv[1]))
        return 0
    if argv[:1] == ["unit"]:  # Started by `service`.
        unit(Path(argv[1]))
        return 0
    try:
        if argv[:1] in (["systemctl"], ["systemd-run"]):  # Called by t3rig.update.
            print(system(argv[0], Path(argv[1]), argv[2:]))
            return 0
        said, code = carry_out(**vars(parser().parse_args(argv)))
    except (Refused, TaskError, OSError, subprocess.TimeoutExpired) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(said)
    return code


if __name__ == "__main__":
    sys.exit(main())
