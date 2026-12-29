"""Load tasks.yaml: the tracker, the kinds of task, and the workflows that chain them."""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from t3rig.boards import BoardConfig, Service
from t3rig.mcp import ACCESS_LEVELS
from t3rig.services import CODE_HOSTS, TRACKERS
from t3rig.threads import PROVIDERS, TaskError

STATES = {
    "ready": "rig-queue",
    "running": "in-progress",
    "review": "in-review",
    "blocked": "needs-answer",
    "done": "done",
}
APPROVE = "approve"  # The column a finished card waits in at its merge request: see `review`.
APPROVE_LABEL = "approve"


class LabelError(TaskError):
    """A card's labels don't choose one workflow. `why` is a key of the scheduler's `WHY`."""

    def __init__(self, message: str, why: str):
        super().__init__(message)
        self.why = why


OLD_KEYS = ("max_review_rounds", "check_once")  # Of a workflow. `reviews` has replaced them.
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
    reviews: int  # How often each of its checks may look at a card. With 0, none runs.
    then: str | None = None  # The workflow that follows, once a person approves.
    old_rounds: bool = False  # `reviews` is from `max_review_rounds`, or from leaving that out.


@dataclass(frozen=True)
class GoLive:
    """What brings a merged change into use, in the project's main folder."""

    run: str  # The command that goes live.
    check: str | None = None  # Says whether it worked, also when t3rig can't tell.


@dataclass(frozen=True)
class Project:
    cwd: Path
    tracker: BoardConfig
    tasks: dict[str, Template]
    workflows: dict[str, Workflow]
    default: str | None
    parallel: int
    worktrees: bool
    merge_requests: bool = False  # Finished work waits at its merge request, in Approve.
    go_live: GoLive | None = None  # Run after a merge. Without it, the merge is the end.
    wake_lead: int | None = None  # Minutes without a message before the lead is woken.
    code: BoardConfig | None = None  # Where the code is, if `tasks.yaml` says. It has no states.
    source: Path | None = None  # Its tasks.yaml, which the Settings page writes.

    @property
    def code_host(self) -> BoardConfig | None:
        """The host and repository of the code and its merge requests. None if t3rig doesn't know
        it, because the tracker hosts no code and there's no `code`. `merge_requests` needs it."""
        return self.code or (self.tracker if self.tracker.kind in CODE_HOSTS else None)

    @property
    def apart(self) -> bool:
        """Whether the code lives in another repository than the board, or on another host."""
        code = self.code_host
        return bool(code) and code.address.casefold() != self.tracker.address.casefold()

    def builder(self, flow: Workflow) -> int:
        """The step that builds: the one the workflow's last check returns to. Without such a check,
        it's the first that isn't one and can't wait for other cards, or else the first. If it's a
        check, which can be left out, it's the last step before it that isn't one."""
        checks = [self.tasks[s].returns_to for s in flow.steps if self.tasks[s].returns_to]
        if checks and checks[-1] in flow.steps:
            return self.not_a_check(flow, flow.steps.index(checks[-1]))
        tasks = [self.tasks[s] for s in flow.steps]
        step = next((i for i, t in enumerate(tasks) if not t.returns_to and not t.waits), 0)
        return self.not_a_check(flow, step)

    def not_a_check(self, flow: Workflow, step: int) -> int:
        """This step, or if it's a check, the last one before it that isn't, or else the first in
        the workflow. A workflow with only checks has none."""
        others = [i for i, s in enumerate(flow.steps) if not self.tasks[s].returns_to]
        if step in others or not others:
            return step
        return max((i for i in others if i < step), default=others[0])

    def has_checks(self, flow: Workflow) -> bool:
        return any(self.tasks[s].returns_to for s in flow.steps)

    def used_up(self, flow: Workflow, step: int, looks: list[int]) -> bool:
        """Whether this step is a check that may not look any more. `looks` has each step that has
        looked, once for each time."""
        return bool(self.tasks[flow.steps[step]].returns_to) and looks.count(step) >= flow.reviews

    def upcoming(self, flow: Workflow, step: int = 0, looks: list[int] | None = None) -> list[int]:
        """The steps still to run from this one on, without the checks that are `used_up`."""
        steps = range(step, len(flow.steps))
        return [i for i in steps if not self.used_up(flow, i, looks or [])]

    def place_from(self, choice: str) -> int | None:
        """The step from which a card with this workflow keeps its place until it's merged and
        live: its builder's. None if it never does, because nothing is merged at its end."""
        try:
            flow = self.select(frozenset({choice}))[1]
        except TaskError:
            return None
        step = self.builder(flow)
        waits = self.tasks[flow.steps[step]].waits
        return step if self.merge_requests and not flow.then and not waits else None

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
            raise LabelError("choose a single workflow:: or task:: label", "labels")
        choice = choices[0] if choices else f"workflow::{self.default or ''}"
        kind, name = choice.split("::", 1)
        if kind == "task" and name in self.tasks:
            return choice, Workflow((name,), 1)
        if kind == "workflow" and name in self.workflows:
            return choice, self.workflows[name]
        raise LabelError(f"missing or unknown task selection {choice}", "label")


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


def check_reviews(value: Any, name: str, steps: tuple[str, ...], tasks: dict[str, Template]) -> int:
    """A workflow's `reviews`, by its rules."""
    if type(value) is not int or value < 0:
        raise TaskError(f"{name}: reviews must be a whole number, 0 or more")
    if not value and all(tasks[s].returns_to for s in steps):
        raise TaskError(f"{name}: reviews can't be 0, because all of its steps are checks")
    return value


def reviews_of(flow: dict[str, Any], checks: list[str]) -> Any:
    """What a workflow with these checks has as `reviews`, also from the keys before it."""
    once = flow.get("check_once") or []
    all_once = bool(once) and all(step in once for step in checks)
    return flow.get("reviews", 1 if all_once else flow.get("max_review_rounds", 2))


def check_effort(name: str, model: str | None, effort: str | None) -> None:
    if effort and not model:
        raise TaskError(f"{name}: effort needs a model")


def check_places(worktrees: bool, parallel: int) -> None:
    if parallel > 1 and not worktrees:
        raise TaskError("max_parallel above 1 needs worktrees")


def with_approve(states: dict[str, str], label: str | None) -> dict[str, str]:
    """The states with the approve column before Done, or without it."""
    rest = {k: v for k, v in states.items() if k not in {APPROVE, "done"}}
    return rest | ({APPROVE: label} if label else {}) | {"done": states["done"]}


def repository(data: dict, where: str, kinds: dict[str, Service]) -> BoardConfig:
    """The tracker or the code, without the states. Its service checks the settings."""
    kind = string(data.get("kind"), f"{where}.kind")
    if kind not in kinds:
        raise TaskError(f"unknown {where} {kind}, choose from {sorted(kinds)}")
    repo = string(data.get("repo"), f"{where}.repo")
    host = string(data["host"], f"{where}.host") if "host" in data else None
    project = string(data["project_id"], "project_id") if "project_id" in data else None
    config = BoardConfig(kind, repo, {}, project, host)
    if problem := kinds[kind].problem(config, where):
        raise TaskError(problem)
    return config


def code_config(raw: Any) -> BoardConfig:
    data = mapping(raw, "code", {"kind", "repo", "host"})
    return repository(data, "code", CODE_HOSTS)


def board_config(raw: Any) -> BoardConfig:
    data = mapping(raw, "tracker", {"kind", "repo", "states", "project_id", "host"})
    config = repository(data, "tracker", TRACKERS)
    states = STATES.copy()
    if "states" in data:
        for key, value in mapping(data["states"], "states", {*STATES, APPROVE}).items():
            states[key] = string(value, key)
    states = with_approve(states, states.get(APPROVE))
    if len(set(x.casefold() for x in states.values())) != len(states) or any(
        "," in v or v.startswith(("task::", "workflow::")) for v in states.values()
    ):
        raise TaskError("states must be distinct names without commas or task/workflow prefixes")
    return replace(config, states=states)


def load_project(path: Path) -> Project:
    try:
        return parse_project(path.read_bytes().decode(), path)
    except (OSError, UnicodeError) as exc:
        raise TaskError(f"cannot load {path}: {exc}") from exc


def parse_project(text: str, path: Path, there: Callable[[Path], bool] = Path.exists) -> Project:
    """The project that this text would give as the file at `path`, by all the rules. `there` says
    whether a file or folder that it names exists."""
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise TaskError(f"cannot load {path}: {exc}") from exc
    data = mapping(
        raw,
        "project",
        {
            "cwd",
            "tracker",
            "code",
            "tasks",
            "workflows",
            "default_workflow",
            "max_parallel",
            "worktrees",
            "merge_requests",
            "go_live",
            "wake_lead_minutes",
        },
    )
    cwd = (path.parent / string(data.get("cwd", "."), "cwd")).resolve()
    if not there(cwd) or cwd.is_file():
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
        check_effort(name, model, effort)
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
            if not there(skill) or skill.is_dir():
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
        flow = mapping(value, name, {"steps", "reviews", "then", *OLD_KEYS})
        steps = flow.get("steps")
        if (
            not isinstance(steps, list)
            or not steps
            or any(not isinstance(s, str) or s not in tasks for s in steps)
        ):
            raise TaskError(f"{name}: steps must list known tasks")
        once = flow.get("check_once", [])
        if not isinstance(once, list) or any(
            not isinstance(s, str) or s not in steps or not tasks[s].returns_to for s in once
        ):
            raise TaskError(f"{name}: check_once must list steps that have returns_to")
        if "reviews" in flow and (old := [key for key in OLD_KEYS if key in flow]):
            raise TaskError(f"{name}: reviews replaces {' and '.join(old)}, so leave that out")
        positive(flow.get("max_review_rounds", 2), "max_review_rounds")
        checks = [s for s in steps if tasks[s].returns_to]
        workflows[name] = Workflow(
            tuple(steps),
            check_reviews(reviews_of(flow, checks), name, steps, tasks),
            string(flow["then"], "then") if "then" in flow else None,
            old_rounds="reviews" not in flow and not (once and set(checks) <= set(once)),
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
    if not isinstance(worktrees, bool):
        raise TaskError("worktrees must be true or false")
    check_places(worktrees, parallel)
    tracker = board_config(data.get("tracker"))
    merge_requests = data.get("merge_requests", False)
    if not isinstance(merge_requests, bool):
        raise TaskError("merge_requests must be true or false")
    if merge_requests and not worktrees:
        raise TaskError("merge_requests needs worktrees, for each card's branch")
    if merge_requests and "code" not in data and tracker.kind not in CODE_HOSTS:
        name = TRACKERS[tracker.kind].name
        raise TaskError(f"merge_requests needs `code`, because {name} hosts no code")
    if not merge_requests:
        if APPROVE in tracker.states:
            raise TaskError("states.approve is the column for merge requests: set merge_requests")
    elif APPROVE not in tracker.states:
        states = with_approve(tracker.states, APPROVE_LABEL)
        if len({x.casefold() for x in states.values()}) != len(states):
            raise TaskError("states must be distinct names: name the approve column")
        tracker = replace(tracker, states=states)
    go_live = None
    if "go_live" in data:
        live = mapping(data["go_live"], "go_live", {"run", "check"})
        if not merge_requests:
            raise TaskError("go_live runs after a merge, so it needs merge_requests")
        check = string(live["check"], "go_live.check") if "check" in live else None
        go_live = GoLive(string(live.get("run"), "go_live.run"), check)
    wake_lead = None
    if "wake_lead_minutes" in data:
        wake_lead = positive(data["wake_lead_minutes"], "wake_lead_minutes")
    return Project(
        cwd,
        tracker,
        tasks,
        workflows,
        default,
        parallel,
        worktrees,
        merge_requests,
        go_live,
        wake_lead,
        code_config(data["code"]) if "code" in data else None,
        path.absolute(),
    )
