"""Load tasks.yaml: the tracker, the kinds of task, and the workflows that chain them."""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from t3rig.services import CODE_HOSTS, TRACKERS, repo_address
from t3rig.services.boards import BoardConfig, Service
from t3rig.t3.mcp import ACCESS_LEVELS
from t3rig.t3.threads import PROVIDERS, TaskError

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


class SettingError(TaskError):
    """A rule of tasks.yaml that one of its settings breaks. `setting` is its name, as in
    `settings.settings`, or "" if it's about no single one."""

    def __init__(self, message: str, setting: str = ""):
        super().__init__(message)
        self.setting = setting


FLAGS = {"talks": False, "comments": True, "writes_spec": False, "waits": False}  # By default.
ROLE_FIELDS = ("provider", "model", "effort", "mode", *FLAGS, "returns_to", "instructions")
TASK_KEYS = {*ROLE_FIELDS, "skills"}
FLOW_FIELDS = ("steps", "reviews", "then")
REVIEWS = 2  # What a workflow has that says nothing.
# How the pages look: what each setting can be, the first by default. `main_color` can also be any
# color, and None is the theme's own.
LOOK = {
    "theme": ("harbour", "pine", "plum", "graphite", "clay", "rosewood", "onyx"),
    "main_color": (None,),
    "light_or_dark": ("device", "light", "dark"),
    "board_layout": ("row", "band"),
    "text_size": ("normal", "large", "larger"),
}
USUAL_LOOK = {name: values[0] for name, values in LOOK.items()}
LOWEST = ACCESS_LEVELS[0]  # The `mode` of a task that names none.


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
    # Only for a card at work: what each of its steps returned to when it started, by task.
    returns: Mapping[str, str | None] = field(default_factory=dict, compare=False)
    # The same for the steps that could wait for other cards.
    waits: Sequence[str] | None = field(default=None, compare=False)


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
    look: Mapping[str, str | None] = field(default_factory=USUAL_LOOK.copy)  # By name, as `LOOK`.
    source: Path | None = None  # Its tasks.yaml, which the Settings page writes.
    uploads: tuple[BoardConfig, ...] = ()  # More hosts whose pictures the pages show. No `repo`.

    @property
    def code_host(self) -> BoardConfig | None:
        """The host and repository of the code and its merge requests. None if t3rig doesn't know
        it, because the tracker hosts no code and there's no `code`. `merge_requests` needs it."""
        return self.code or (self.tracker if self.tracker.kind in CODE_HOSTS else None)

    @property
    def apart(self) -> bool:
        """Whether the code lives in another repository than the board, or on another host."""
        code = self.code_host
        return bool(code) and repo_address(code).casefold() != repo_address(self.tracker).casefold()

    def returns_to(self, flow: Workflow, name: str) -> str | None:
        """What this step of the workflow returns to: None if it isn't a check. For a task that's
        gone from tasks.yaml, it's what it was when the card started."""
        task = self.tasks.get(name)
        return task.returns_to if task else flow.returns.get(name)

    def builder(self, flow: Workflow) -> int:
        """The step that builds: the one the workflow's last check returns to. Without such a check,
        it's the first that isn't one and can't wait for other cards, or else the first. If it's a
        check, which can be left out, it's the last step before it that isn't one. A card at work
        keeps the one it started with."""
        targets = [
            flow.returns[s] if s in flow.returns else self.returns_to(flow, s) for s in flow.steps
        ]
        checks = [target for target in targets if target]
        if checks and checks[-1] in flow.steps:
            return self.not_a_check(flow, flow.steps.index(checks[-1]), targets)
        waits = self.waiting(flow) if flow.waits is None else flow.waits
        found = (i for i, s in enumerate(flow.steps) if not targets[i] and s not in waits)
        return self.not_a_check(flow, next(found, 0), targets)

    def waiting(self, flow: Workflow) -> list[str]:
        """The steps that can wait for other cards."""
        return [s for s in flow.steps if s in self.tasks and self.tasks[s].waits]

    def not_a_check(
        self, flow: Workflow, step: int, targets: list[str | None] | None = None
    ) -> int:
        """This step, or if it's a check, the last one before it that isn't, or else the first in
        the workflow. A workflow with only checks has none. `targets` has what each step returns
        to, if that isn't how it is now."""
        targets = targets or [self.returns_to(flow, s) for s in flow.steps]
        others = [i for i, target in enumerate(targets) if not target]
        if step in others or not others:
            return step
        return max((i for i in others if i < step), default=others[0])

    def back_from(self, flow: Workflow, step: int, target: str | None) -> int | None:
        """The step that gets the findings of the check at this one, whose `returns_to` is this
        `target`. If that isn't an earlier step, because it was changed while the card was at work,
        it's the nearest earlier step that isn't a check. None if the check can't send it back."""

        def last(name: str | None) -> int | None:
            return max((i for i in range(step) if flow.steps[i] == name), default=None)

        if target is None or (found := last(target)) is not None:
            return None if target is None else found
        name = flow.steps[step]
        if name not in flow.returns or flow.returns[name] == target:
            return None
        others = [i for i in range(step) if not self.returns_to(flow, flow.steps[i])]
        return max(others, default=last(flow.returns[name]))

    def has_checks(self, flow: Workflow) -> bool:
        return any(self.returns_to(flow, s) for s in flow.steps)

    def used_up(self, flow: Workflow, step: int, looks: list[int]) -> bool:
        """Whether this step is a check that may not look any more. `looks` has each step that has
        looked, once for each time."""
        check = self.returns_to(flow, flow.steps[step])
        return bool(check) and looks.count(step) >= flow.reviews

    def upcoming(self, flow: Workflow, step: int = 0, looks: list[int] | None = None) -> list[int]:
        """The steps still to run from this one on, without the checks that are `used_up`."""
        steps = range(step, len(flow.steps))
        return [i for i in steps if not self.used_up(flow, i, looks or [])]

    def place_from(self, flow: Workflow) -> int | None:
        """The step from which a card with this workflow keeps its place until it's merged and
        live: its builder's. None if it never does, because nothing is merged at its end."""
        step = self.builder(flow)
        task = self.tasks.get(flow.steps[step])
        waits = bool(task) and task.waits
        return step if self.merge_requests and not flow.then and not waits else None

    def faults(self) -> dict[tuple[str, str], str]:
        """What's wrong with workflows that load all the same, by the workflow and its check. The
        pages make no new ones."""
        found = {}
        for name, flow in self.workflows.items():
            for i, step in enumerate(flow.steps):
                target = self.tasks[step].returns_to
                if target and target not in flow.steps[:i]:
                    found.setdefault(
                        (name, step),
                        f"{name}: the check {step} returns to {target}, which isn't an earlier "
                        "step, so nobody could fix its findings",
                    )
        return found

    @property
    def selectors(self) -> list[str]:
        """The labels that choose a card's workflow or single task."""
        return [f"workflow::{n}" for n in self.workflows] + [f"task::{n}" for n in self.tasks]

    def column(self, flow: Workflow, task: str) -> str:
        """The board state a card is in while this task runs: checks have their own column."""
        return "review" if self.returns_to(flow, task) else "running"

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


def look_field(name: str, value: Any) -> str:
    """One of `LOOK` that isn't left out, by its rules."""
    if name == "main_color":
        if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise SettingError(f'{name} must be a color in quotes, such as "#2b4c80"', name)
    elif value not in LOOK[name]:
        raise SettingError(f"{name} must be one of {', '.join(LOOK[name])}", name)
    return value


def check_reviews(value: Any, name: str, steps: tuple[str, ...], tasks: dict[str, Template]) -> int:
    """A workflow's `reviews`, by its rules."""
    setting = f"workflows.{name}.reviews"
    if type(value) is not int or value < 0:
        raise SettingError(f"{name}: reviews must be a whole number, 0 or more", setting)
    if not value and all(tasks[s].returns_to for s in steps):
        raise SettingError(
            f"{name}: reviews can't be 0, because all of its steps are checks", setting
        )
    return value


def check_effort(name: str, model: str | None, effort: str | None) -> None:
    if effort and not model:
        raise SettingError(f"{name}: effort needs a model", f"tasks.{name}.effort")


def role_field(name: str, key: str, value: Any) -> Any:
    """One of `ROLE_FIELDS` of a task, by its own rules. None is one that's left out."""
    setting = f"tasks.{name}.{key}"
    if key in FLAGS:
        if value is None:
            return FLAGS[key]
        if not isinstance(value, bool):
            raise SettingError(f"{name}: {', '.join(FLAGS)} must be true or false", setting)
        return value
    if value is None and key == "mode":
        return LOWEST
    if value is None and key in ("model", "effort", "returns_to"):
        return None
    try:
        value = string(value, key)
    except TaskError as error:
        raise SettingError(f"{name}: {error}", setting) from None
    if key in ("provider", "mode") and value not in (
        PROVIDERS if key == "provider" else ACCESS_LEVELS
    ):
        raise SettingError(f"{name}: unsupported provider or mode", setting)
    return value


def check_steps(name: str, steps: Any, tasks: Mapping[str, Any]) -> tuple[str, ...]:
    """A workflow's `steps`, by their rules."""
    why, setting = f"{name}: steps must list known tasks", f"workflows.{name}.steps"
    if not isinstance(steps, list | tuple) or not steps:
        raise SettingError(f"{why}, at least one", setting)
    unknown = [s for s in steps if not isinstance(s, str) or s not in tasks]
    if unknown:
        raise SettingError(f"{why}, and there's no {unknown[0]}", setting)
    return tuple(steps)


def check_links(
    tasks: dict[str, Template], workflows: dict[str, Workflow], default: str | None
) -> None:
    """The rules about what names something else."""
    for name, task in tasks.items():
        if task.returns_to and (task.returns_to not in tasks or task.returns_to == name):
            raise SettingError(
                f"{name}: returns_to must name another task", f"tasks.{name}.returns_to"
            )
    for name, flow in workflows.items():
        check_steps(name, flow.steps, tasks)
        check_reviews(flow.reviews, name, flow.steps, tasks)
        if flow.then and (flow.then not in workflows or flow.then == name):
            raise SettingError(f"{name}: then must name another workflow", f"workflows.{name}.then")
    if default is not None and default not in workflows:
        raise SettingError("unknown default_workflow", "default_workflow")


def check_name(name: Any) -> None:
    if not isinstance(name, str) or not re.fullmatch(r"[\w.-]+", name):
        raise SettingError(
            f"invalid task or workflow name {name!r}: use letters, digits, `.`, `_` and `-`", "name"
        )


def check_places(worktrees: bool, parallel: int) -> None:
    if parallel > 1 and not worktrees:
        raise SettingError("max_parallel above 1 needs worktrees", "max_parallel")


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


def upload_hosts(raw: Any) -> tuple[BoardConfig, ...]:
    """`uploads`: services that keep pictures the pages show, besides the tracker and the code."""
    if not isinstance(raw, list):
        raise TaskError("uploads must list hosts, each with its kind")
    found = []
    for entry in raw:
        data, kinds = mapping(entry, "uploads", {"kind", "host"}), {*TRACKERS, *CODE_HOSTS}
        kind = string(data.get("kind"), "uploads.kind")
        if kind not in kinds:
            raise TaskError(f"unknown uploads {kind}, choose from {sorted(kinds)}")
        host = string(data["host"], "uploads.host") if "host" in data else None
        found.append(BoardConfig(kind, "", {}, host=host))
    return tuple(found)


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
            "uploads",
            *LOOK,
        },
    )
    cwd = (path.parent / string(data.get("cwd", "."), "cwd")).resolve()
    if not there(cwd) or cwd.is_file():
        raise TaskError(f"missing project directory {cwd}")
    tasks = {}
    for name, value in mapping(data.get("tasks"), "tasks").items():
        task = mapping(value, name, TASK_KEYS)
        fields = {}
        for key in ROLE_FIELDS:
            if key in task and task[key] is None and key != "provider":
                raise TaskError(f"{name}: {key} must not be empty")
            fields[key] = role_field(name, key, task.get(key))
        check_effort(name, fields["model"], fields["effort"])
        files = task.get("skills", [])
        if not isinstance(files, list):
            raise TaskError("skills must list paths to Markdown files")
        skills = tuple((path.parent / string(f, "skill")).resolve() for f in files)
        for skill in skills:
            if not there(skill) or skill.is_dir():
                raise TaskError(f"missing skill {skill}")
        tasks[name] = Template(name, skills=skills, **fields)
    workflows = {}
    definitions = mapping(data["workflows"], "workflows") if "workflows" in data else {}
    for name, value in definitions.items():
        for old in ("max_review_rounds", "check_once"):
            if isinstance(value, dict) and old in value:
                raise TaskError(f"{name}: {old} doesn't count any more. Use reviews instead")
        flow = mapping(value, name, set(FLOW_FIELDS))
        steps = check_steps(name, flow.get("steps"), tasks)
        workflows[name] = Workflow(
            steps,
            check_reviews(flow.get("reviews", REVIEWS), name, steps, tasks),
            string(flow["then"], "then") if "then" in flow else None,
        )
    for name in (*tasks, *workflows):
        check_name(name)
    default = data.get("default_workflow")
    if default is not None:
        default = string(default, "default_workflow")
    check_links(tasks, workflows, default)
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
        USUAL_LOOK | {name: look_field(name, data[name]) for name in LOOK if name in data},
        path.absolute(),
        upload_hosts(data["uploads"]) if "uploads" in data else (),
    )
