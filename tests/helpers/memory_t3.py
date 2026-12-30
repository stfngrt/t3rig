"""A stand-in for T3 Code, for tests."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from t3rig.t3.t3 import T3Error
from t3rig.t3.threads import MAX_MESSAGE, length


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
