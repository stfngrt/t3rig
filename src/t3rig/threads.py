"""T3 threads, behind one interface, and launching one with its settings checked.

Which of T3's two interfaces an action uses, the `t3` CLI or the signed-in `/mcp` tools, stays
inside the adapters: `T3Code` for a running T3 Code, and `MemoryT3` for tests.
"""

import re
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from t3rig.mcp import McpClient, credential_version
from t3rig.t3 import T3Cli, T3Error

BUSY_STATUSES = {"preparing", "queued", "starting", "running", "waiting"}
PROVIDERS = {"claude-code": "claudeAgent", "codex": "codex"}
EFFORT_OPTIONS = {"claude-code": "effort", "codex": "reasoningEffort"}
# T3 refuses a longer `message` in `t3_thread_send`: "a length of at most 120000". It has no name
# for this limit that t3rig could read.
MAX_MESSAGE = 120_000


class TaskError(Exception):
    """t3rig can't do what was asked."""


class TooLongError(TaskError):
    """A message is over `MAX_MESSAGE`. `why` is a key of the scheduler's `WHY`."""

    why = "long"


def length(text: str) -> int:
    """How long T3 takes a text to be. It counts as JavaScript does, where most emoji are 2."""
    return len(text.encode("utf-16-le", "replace")) // 2


def cut(text: str, size: int) -> str:
    """The start of a text, at most this long by `length`."""
    return text.encode("utf-16-le", "replace")[: 2 * size].decode("utf-16-le", "ignore")


class T3(Protocol):
    """What t3rig needs from T3 Code."""

    def show_thread(self, thread_id: str, messages: int = 1) -> dict[str, Any]:
        """A thread's state under "thread" and its latest messages under "messages"."""
        ...

    def send(self, thread_id: str, message: str) -> None: ...

    # These need the /mcp sign-in, which is made on first use.
    def projects(self) -> list[dict[str, Any]]: ...

    def launch(self, **arguments: Any) -> dict[str, Any]:
        """Start an idle thread with `t3_thread_launch`'s arguments."""
        ...

    def interrupt(self, thread_id: str, reason: str) -> None: ...

    def archive(self, thread_id: str) -> None:
        """Hide a thread that never got its task: there's nothing in it to read."""
        ...

    def settle(self, thread_id: str) -> None:
        """Move a thread whose work is over to T3's Settled list. Settling it again is no error."""
        ...


class Tools(Protocol):
    def call(self, tool: str, **arguments: Any) -> Any: ...


class T3Code:
    """The adapter for a running T3 Code: the `t3` CLI, and /mcp for what the CLI can't do."""

    def __init__(
        self, cli: T3Cli | None = None, connect: Callable[[], Tools] = McpClient.from_credential
    ) -> None:
        self.cli = cli or T3Cli()
        self.connect = connect
        self.tools: Tools | None = None
        self.version: Any = None  # Of the credential that `tools` signed in with.

    def _call(self, tool: str, **arguments: Any) -> Any:
        version = credential_version()
        if self.tools is None or version != self.version:
            self.tools, self.version = self.connect(), version
        try:
            return self.tools.call(tool, **arguments)
        except T3Error:
            self.tools = None  # Sign in afresh next time, in case the session went stale.
            raise

    def show_thread(self, thread_id: str, messages: int = 1) -> dict[str, Any]:
        return self.cli.show_thread(thread_id, messages)

    def send(self, thread_id: str, message: str) -> None:
        self.cli.send(thread_id, message)

    def projects(self) -> list[dict[str, Any]]:
        projects: list[dict[str, Any]] = []
        cursor = None
        while True:
            args = {"limit": 100, **({"cursor": cursor} if cursor is not None else {})}
            page = self._call("t3_project_list", **args)
            projects += page.get("projects", [])
            cursor = page.get("nextCursor")
            if cursor is None:
                return projects

    def launch(self, **arguments: Any) -> dict[str, Any]:
        return self._call("t3_thread_launch", **arguments)

    def interrupt(self, thread_id: str, reason: str) -> None:
        self._call("t3_thread_interrupt", threadId=thread_id, reason=reason)

    def archive(self, thread_id: str) -> None:
        self._call("t3_thread_organize", action="archive", threadId=thread_id)

    def settle(self, thread_id: str) -> None:
        self._call("t3_thread_organize", action="settle", threadId=thread_id)


@dataclass
class MemoryT3:
    """The in-memory adapter: threads, messages and what was sent, with no T3 running.

    Unlike real T3, a send doesn't start a run or change the thread's status. Tests that depend on
    those set the thread with `put`. As in real T3, it brings a settled thread back. Each `say` is
    a turn of its own, with its own `runId`, unless it's given one.
    """

    provider: str = "claudeAgent"
    project_root: str = "/"
    applied_mode: str | None = None  # Launch with this mode whatever was asked.
    threads: list[dict[str, Any]] = field(default_factory=list)  # Newest first.
    archived: list[dict[str, Any]] = field(default_factory=list)
    settled: list[dict[str, Any]] = field(default_factory=list)
    messages: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    sent: list[tuple[str, str]] = field(default_factory=list)
    launched: list[dict[str, Any]] = field(default_factory=list)

    def put(self, title: str, **fields: Any) -> dict[str, Any]:
        """Add a thread as the newest, or update the one with the same id (default `id-<title>`)."""
        thread_id = fields.pop("threadId", f"id-{title}")
        found = next((t for t in self.threads if t["threadId"] == thread_id), None)
        if found is None:
            found = {"threadId": thread_id, "title": title, "link": f"http://t3/{thread_id}"}
            self.threads.insert(0, found)
        found.update(fields)
        return found

    def say(
        self, thread_id: str, text: str, role: str = "assistant", run_id: str | None = None
    ) -> None:
        said = self.messages.setdefault(thread_id, [])
        run_id = run_id or f"run:{thread_id}:{sum(map(len, self.messages.values()))}"
        said.append({"role": role, "text": text, "runId": run_id})

    def _find(self, thread_id: str) -> dict[str, Any]:
        for thread in [*self.threads, *self.archived, *self.settled]:
            if thread["threadId"] == thread_id:
                return thread
        raise T3Error(f"`thread show` exited 1: Thread {thread_id} is no longer available.")

    def show_thread(self, thread_id: str, messages: int = 1) -> dict[str, Any]:
        thread = self._find(thread_id)
        latest = self.messages.get(thread_id, [])[-messages:] if messages else []
        return {"thread": thread, "messages": latest}

    def send(self, thread_id: str, message: str) -> None:
        thread = self._find(thread_id)
        if thread in self.archived:
            raise T3Error(f"`thread send` exited 1: Thread {thread_id} is no longer available.")
        if length(message) > MAX_MESSAGE:
            raise T3Error(f'`thread send` exited 1: at most {MAX_MESSAGE} at ["message"]')
        if thread in self.settled:
            self.settled.remove(thread)
            self.threads.insert(0, thread)
            thread["settled"] = False
        self.sent.append((thread_id, message))

    def projects(self) -> list[dict[str, Any]]:
        return [{"id": "p1", "workspaceRoot": self.project_root}]

    def launch(self, **arguments: Any) -> dict[str, Any]:
        self.launched.append(arguments)
        selection = arguments.get("modelSelection", {})
        thread = self.put(
            arguments["title"],
            status="idle",
            providerInstanceId=selection.get("instanceId", self.provider),
            model=selection.get("model", "default-model"),
            runtimeMode=self.applied_mode or arguments.get("runtimeMode", "full-access"),
        )
        workspace = arguments.get("workspaceStrategy") or {}
        if workspace.get("type") == "existing_worktree":
            thread["worktreePath"] = workspace["worktreePath"]
        elif workspace.get("type") == "worktree":
            # Real T3 checks out a worktree here; this only makes the folder.
            path = Path(self.project_root) / ".t3-worktrees" / workspace["branch"]
            path.mkdir(parents=True, exist_ok=True)
            thread.update(worktreePath=str(path), branch=workspace["branch"])
        options = [{"id": k, "value": v} for k, v in selection.get("options", {}).items()]
        return {"threadId": thread["threadId"], "modelSelection": {"options": options}}

    def interrupt(self, thread_id: str, reason: str) -> None:
        self._find(thread_id)["status"] = "interrupted"

    def archive(self, thread_id: str) -> None:
        thread = self._find(thread_id)
        (self.settled if thread in self.settled else self.threads).remove(thread)
        self.archived.insert(0, thread)
        thread["archived"] = True

    def settle(self, thread_id: str) -> None:
        thread = self._find(thread_id)
        if thread in self.threads:
            self.threads.remove(thread)
            self.settled.insert(0, thread)
        thread["settled"] = True


def is_busy(thread: dict[str, Any]) -> bool:
    return thread.get("status") in BUSY_STATUSES or bool(thread.get("activeRunId"))


def project_id(t3: T3, directory: Path) -> str:
    """The T3 project holding this folder; the deepest one if several do."""
    holding = [
        p
        for p in t3.projects()
        if p.get("workspaceRoot") and directory.is_relative_to(p["workspaceRoot"])
    ]
    if not holding:
        raise TaskError(f"{directory} isn't inside a T3 project; add it with `t3 project add`")
    return max(holding, key=lambda p: len(p["workspaceRoot"]))["id"]


def archive_quietly(t3: T3, thread_id: str) -> None:
    with suppress(T3Error):  # The caller is already reporting the failure that led here.
        t3.archive(thread_id)


def settle_quietly(t3: T3, thread_id: str) -> None:
    with suppress(T3Error):
        t3.settle(thread_id)


# How T3 refuses a model its provider doesn't have, or an effort the model doesn't have.
MODEL_REFUSED = re.compile(
    r"Model .+?(?: is not advertised by provider | needs provider | rejected options: ).*", re.S
)


def launch_checked(
    t3: T3,
    title: str,
    workspace: dict[str, Any] | None,
    cwd: Path,
    provider: str,
    mode: str,
    model: str | None = None,
    effort: str | None = None,
) -> dict[str, Any]:
    """Launch an idle thread and verify its settings before giving it work."""
    arguments: dict[str, Any] = {
        "projectId": project_id(t3, cwd),
        "title": title,
        "runtimeMode": mode,
        **({"workspaceStrategy": workspace} if workspace else {}),
    }
    option = EFFORT_OPTIONS[provider]
    if model:
        arguments["modelSelection"] = {
            "instanceId": PROVIDERS[provider],
            "model": model,
            **({"options": {option: effort}} if effort else {}),
        }
    try:
        launched = t3.launch(**arguments)
    except T3Error as error:
        if found := MODEL_REFUSED.search(str(error)):  # Trying again wouldn't help.
            reason = found[0].partition('","')[0].rstrip('"} ')  # T3 can send it as JSON.
            raise TaskError(
                f"T3 refused this step's model or effort: {reason} Change it on t3rig's page "
                "Settings or in tasks.yaml, then move this card to Ready."
            ) from error
        raise
    thread_id = launched["threadId"]
    thread = t3.show_thread(thread_id, messages=0).get("thread", {})
    applied = launched.get("modelSelection", {}).get("options") or []
    checks = [
        ("mode", mode, thread.get("runtimeMode")),
        ("provider", PROVIDERS[provider], thread.get("providerInstanceId")),
        ("model", model, thread.get("model")),
        ("effort", effort, next((o.get("value") for o in applied if o.get("id") == option), None)),
    ]
    for setting, wanted, actual in checks:
        if wanted is not None and wanted != actual:
            archive_quietly(t3, thread_id)
            raise TaskError(
                f"wanted {setting} {wanted}, but T3 applied {actual}; "
                "archived the thread before it started"
            )
    return {**thread, "threadId": thread_id}


def wait_for_worktree(
    t3: T3, thread_id: str, sleep: Callable[[float], None], wait_seconds: float
) -> str | None:
    """The thread's worktree path. T3 checks the worktree out after the launch returns.

    If the branch already exists without a worktree, T3 never makes one and gives no error."""
    deadline = time.monotonic() + wait_seconds
    while True:
        path = t3.show_thread(thread_id, messages=0).get("thread", {}).get("worktreePath")
        if path or time.monotonic() >= deadline:
            return path
        sleep(1)
