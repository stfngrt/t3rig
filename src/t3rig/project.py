"""Load tasks.yaml: the tracker, the kinds of task, and the workflows that chain them."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from t3rig.boards import ADAPTERS, BoardConfig
from t3rig.mcp import ACCESS_LEVELS
from t3rig.threads import PROVIDERS, TaskError

STATES = {
    "ready": "rig-queue",
    "running": "in-progress",
    "review": "in-review",
    "blocked": "needs-answer",
    "done": "done",
}

TASK_KEYS = {
    "provider",
    "model",
    "effort",
    "mode",
    "instructions",
    "skills",
    "returns_to",
    "waits",
    "writes_spec",
    "comments",
    "talks",
}


@dataclass(frozen=True)
class Template:
    name: str
    provider: str
    model: str | None
    effort: str | None
    mode: str
    instructions: str
    skills: tuple[Path, ...]
    returns_to: str | None = None  # A check: the earlier step it can send work back to.
    waits: bool = False  # Can pause until other cards are done.
    writes_spec: bool = False  # Its reply becomes the card's description.
    comments: bool = True  # Whether it sees the card's comments, or only the description.
    talks: bool = False  # A reply without an ending line asks the operator, in the same thread.


@dataclass(frozen=True)
class Workflow:
    steps: tuple[str, ...]
    max_review_rounds: int
    then: str | None = None  # The workflow that follows, once a person approves.


@dataclass(frozen=True)
class Project:
    cwd: Path
    tracker: BoardConfig
    tasks: dict[str, Template]
    workflows: dict[str, Workflow]
    default: str | None
    parallel: int
    worktrees: bool

    @property
    def selectors(self) -> list[str]:
        """The labels that choose a card's workflow or single task."""
        return [f"workflow::{n}" for n in self.workflows] + [f"task::{n}" for n in self.tasks]

    def column(self, task: str) -> str:
        """The board state a card is in while this task runs: checks have their own column."""
        return "review" if self.tasks[task].returns_to else "running"

    def select(self, labels: frozenset[str]) -> tuple[str, Workflow]:
        choices = [x for x in labels if x.startswith(("workflow::", "task::"))]
        if len(choices) > 1:
            raise TaskError("choose a single workflow:: or task:: label")
        choice = choices[0] if choices else f"workflow::{self.default or ''}"
        kind, name = choice.split("::", 1)
        if kind == "task" and name in self.tasks:
            return choice, Workflow((name,), 1)
        if kind == "workflow" and name in self.workflows:
            return choice, self.workflows[name]
        raise TaskError(f"missing or unknown task selection {choice}")


def mapping(value: Any, where: str, keys: set[str] | None = None) -> dict:
    if not isinstance(value, dict) or not value or not all(isinstance(k, str) for k in value):
        raise TaskError(f"{where} must be a non-empty mapping")
    if keys and (unknown := value.keys() - keys):
        raise TaskError(f"unknown {where} keys: {sorted(unknown)}")
    return value


def string(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TaskError(f"{where} must be a non-empty string")
    return value.strip()


def positive(value: Any, where: str) -> int:
    if type(value) is not int or value < 1:
        raise TaskError(f"{where} must be a positive integer")
    return value


def board_config(raw: Any) -> BoardConfig:
    data = mapping(raw, "tracker", {"kind", "repo", "states", "project_id", "host"})
    kind = string(data.get("kind"), "tracker.kind")
    if kind not in ADAPTERS:
        raise TaskError(f"unknown tracker {kind}, choose from {sorted(ADAPTERS)}")
    repo = string(data.get("repo"), "tracker.repo")
    if kind in {"github", "gitlab"} and (
        not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)+", repo)
        or (kind == "github" and repo.count("/") != 1)
        or set(repo.split("/")) & {".", ".."}
    ):
        raise TaskError("expected tracker.repo like owner/repo")
    project = string(data["project_id"], "project_id") if "project_id" in data else None
    if project and kind != "github":
        raise TaskError("project_id selects a GitHub Project")
    host = string(data["host"], "tracker.host") if "host" in data else None
    states = STATES.copy()
    if "states" in data:
        for key, value in mapping(data["states"], "states", set(STATES)).items():
            states[key] = string(value, key)
    if len(set(x.casefold() for x in states.values())) != len(states) or any(
        "," in v or v.startswith(("task::", "workflow::")) for v in states.values()
    ):
        raise TaskError("states must be distinct names without commas or task/workflow prefixes")
    return BoardConfig(kind, repo, states, project, host)


def load_project(path: Path) -> Project:
    try:
        raw = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise TaskError(f"cannot load {path}: {exc}") from exc
    data = mapping(
        raw,
        "project",
        {"cwd", "tracker", "tasks", "workflows", "default_workflow", "max_parallel", "worktrees"},
    )
    cwd = (path.parent / string(data.get("cwd", "."), "cwd")).resolve()
    if not cwd.is_dir():
        raise TaskError(f"missing project directory {cwd}")
    tasks = {}
    for name, value in mapping(data.get("tasks"), "tasks").items():
        task = mapping(value, name, TASK_KEYS)
        provider = string(task.get("provider"), "provider")
        mode = string(task.get("mode", "approval-required"), "mode")
        if provider not in PROVIDERS or mode not in ACCESS_LEVELS:
            raise TaskError(f"{name}: unsupported provider or mode")
        model = string(task["model"], "model") if "model" in task else None
        effort = string(task["effort"], "effort") if "effort" in task else None
        if effort and not model:
            raise TaskError(f"{name}: effort needs a model")
        returns_to = string(task["returns_to"], "returns_to") if "returns_to" in task else None
        flags = {"waits": False, "writes_spec": False, "comments": True, "talks": False}
        flags = {key: task.get(key, default) for key, default in flags.items()}
        if any(not isinstance(value, bool) for value in flags.values()):
            raise TaskError(f"{name}: {', '.join(flags)} must be true or false")
        files = task.get("skills", [])
        if not isinstance(files, list):
            raise TaskError("skills must list paths to Markdown files")
        skills = tuple((path.parent / string(f, "skill")).resolve() for f in files)
        for skill in skills:
            if not skill.is_file():
                raise TaskError(f"missing skill {skill}")
        tasks[name] = Template(
            name,
            provider,
            model,
            effort,
            mode,
            string(task.get("instructions"), name),
            skills,
            returns_to,
            **flags,
        )
    for name, task in tasks.items():
        if task.returns_to and (task.returns_to not in tasks or task.returns_to == name):
            raise TaskError(f"{name}: returns_to must name another task")
    workflows = {}
    definitions = mapping(data["workflows"], "workflows") if "workflows" in data else {}
    for name, value in definitions.items():
        flow = mapping(value, name, {"steps", "max_review_rounds", "then"})
        steps = flow.get("steps")
        if (
            not isinstance(steps, list)
            or not steps
            or any(not isinstance(s, str) or s not in tasks for s in steps)
        ):
            raise TaskError(f"{name}: steps must list known tasks")
        workflows[name] = Workflow(
            tuple(steps),
            positive(flow.get("max_review_rounds", 2), "max_review_rounds"),
            string(flow["then"], "then") if "then" in flow else None,
        )
    for name, flow in workflows.items():
        if flow.then and (flow.then not in workflows or flow.then == name):
            raise TaskError(f"{name}: then must name another workflow")
    for name in (*tasks, *workflows):
        if not re.fullmatch(r"[\w.-]+", name):
            raise TaskError(f"invalid task or workflow name {name!r}")
    default = data.get("default_workflow")
    if default is not None:
        default = string(default, "default_workflow")
    if default is not None and default not in workflows:
        raise TaskError("unknown default_workflow")
    worktrees = data.get("worktrees", True)
    parallel = positive(data.get("max_parallel", 1), "max_parallel")
    if not isinstance(worktrees, bool) or (not worktrees and parallel > 1):
        raise TaskError("worktrees must be boolean and enabled for parallel execution")
    return Project(
        cwd, board_config(data.get("tracker")), tasks, workflows, default, parallel, worktrees
    )
