"""The settings, roles and workflows, which t3rig's pages can change. A change is written into
tasks.yaml and counts at once."""

import hashlib
import json
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from t3rig.config import tasks_file
from t3rig.config.project import (
    FLOW_FIELDS,
    LOOK,
    LOWEST,
    ROLE_FIELDS,
    USUAL_LOOK,
    Project,
    SettingError,
    check_effort,
    check_links,
    check_name,
    check_places,
    check_reviews,
    check_steps,
    look_field,
    parse_project,
    positive,
    role_field,
    string,
)
from t3rig.config.tasks_file import Entry, entries, part
from t3rig.services.boards import card_ref
from t3rig.t3.mcp import ACCESS_LEVELS, read_sign_in
from t3rig.t3.threads import PROVIDERS, TaskError

if TYPE_CHECKING:
    from t3rig.work.scheduler import Scheduler

KINDS = {"tasks": "role", "workflows": "workflow"}  # What the pages call them.
TOP = ("max_parallel", "wake_lead_minutes", "default_workflow", *LOOK)
USUAL_REVIEWS = 1  # What a new workflow has.


def settings(project: Project) -> dict[str, Any]:
    """Every setting that can be changed, by its place in tasks.yaml. None if it's left out."""
    names = [*TOP, *(f"tasks.{name}.{key}" for name in project.tasks for key in ROLE_FIELDS)]
    for name, flow in project.workflows.items():
        names += [f"workflows.{name}.{key}" for key in FLOW_FIELDS]
        if not project.has_checks(flow):
            names.remove(f"workflows.{name}.reviews")
    return {name: setting(project, name) for name in names}


def setting(project: Project, name: str) -> Any:
    """One setting, also the `reviews` of a workflow without checks. KeyError if there's none."""
    if name in TOP:
        return {
            "max_parallel": project.parallel,
            "wake_lead_minutes": project.wake_lead,
            "default_workflow": project.default,
            **project.look,
        }[name]
    kind, _, item = part(name).partition(".")
    key = name.rpartition(".")[2]
    if key not in {"tasks": ROLE_FIELDS, "workflows": FLOW_FIELDS}.get(kind, ()):
        raise KeyError(name)
    value = getattr({"tasks": project.tasks, "workflows": project.workflows}[kind][item], key)
    return list(value) if key == "steps" else value


def listed(values: Mapping[str, Any]) -> str:
    return ", ".join(f"{name} is {shown(value)}" for name, value in values.items())


def shown(value: Any) -> str:
    """A value in one short line."""
    if isinstance(value, bool):
        return str(value).lower()
    text = "left out" if value is None else value if isinstance(value, str) else str(value)
    text = " → ".join(value) if isinstance(value, list) else text
    first = text.partition("\n")[0]
    return text if text == first and len(text) <= 80 else f"{first[:80].rstrip()} …"


def checked(text: str, lines: Mapping[str, Any], wanted: Mapping[str, Any], path: Path) -> str:
    """The text of tasks.yaml with these lines, if it keeps all the rules and only the wanted
    values are new."""
    before = settings(parse_project(text, path))
    new = tasks_file.edit(text, lines)
    if settings(parse_project(new, path)) != before | wanted:
        raise TaskError(f"{', '.join(wanted)} can't be changed here. Change it in tasks.yaml")
    return new


class ChangedError(SettingError):
    """The file has another value than the page showed: `now`."""

    def __init__(self, name: str, now: Any):
        super().__init__(
            f"tasks.yaml was changed meanwhile: {listed({name: now})} there. Save once more if you "
            "still want yours",
            name,
        )
        self.now = now


class AskError(SettingError):
    """Works only if the person agrees to what comes with it: `asks`, a sentence for each. `agreed`
    is what says yes to exactly this change of exactly this file."""

    def __init__(self, asks: list[str], agreed: str, setting: str = ""):
        super().__init__(". ".join(asks), setting)
        self.asks, self.agreed = asks, agreed


@dataclass
class Plan:
    """One save: all of it, or nothing."""

    new: dict[str, Any] = field(default_factory=dict)  # Settings, by name.
    lines: dict[str, Any] = field(default_factory=dict)  # What to write, if not the value itself.
    add: dict[Entry, dict[str, Any]] = field(default_factory=dict)  # Whole ones, as in the file.
    remove: list[Entry] = field(default_factory=list)
    like: str = ""  # Another version of the file, whose way of writing the same is kept.
    lowest: dict[str, str] = field(default_factory=dict)  # A new role's mode that isn't a raise.
    agreed: str = ""  # The person's yes: see `AskError`.
    # Whether a yes also allows a check whose findings nobody could fix. Otherwise it's refused.
    may_break: bool = False


def change(
    scheduler: "Scheduler",
    new: dict[str, Any],
    seen: Mapping[str, Any] | None = None,
    raises: bool = True,
    agreed: str = "",
    diagram: bool = False,
) -> None:
    """Save these settings in tasks.yaml, all or none, and use them from now on. `seen` has what the
    page showed as the file's values. Without it, they must be the ones in use. `raises` says
    whether this browser may raise a role's `mode`. From the `diagram`, a step can be taken out
    that a check sends cards back to, after a yes."""
    save(scheduler, Plan(dict(new), agreed=agreed, may_break=diagram), seen or {}, raises)


def go_back(
    scheduler: "Scheduler",
    name: str,
    seen: Mapping[str, Any] | None = None,
    raises: bool = True,
    agreed: str = "",
) -> None:
    """Give a setting the value of the last commit."""
    text, raw = committed(scheduler)
    if name not in (values := tasks_file.values(raw)):
        raise TaskError(f"git's last commit has no {name} in tasks.yaml to go back to")
    names, (where, _, key) = [name], name.rpartition(".")
    # Without checks in git, the number of reviews came with the page's steps, so it goes with them.
    if key == "steps" and not tasks_file.checks_of(raw, tasks_file.place(name)[1]):
        names.append(f"{where}.reviews")
    lines = {x: tasks_file.written(raw, x) for x in names}
    plan = Plan({x: values[x] for x in names}, lines, like=text, agreed=agreed, may_break=True)
    save(scheduler, plan, seen or {}, raises)


def committed(scheduler: "Scheduler") -> tuple[str, dict[str, Any]]:
    """The last commit's tasks.yaml, as text and as data."""
    project = scheduler.project
    with suppress(TaskError):  # One from another version of t3rig may not load.
        if text := tasks_file.committed_text(project.source, project.cwd):
            return text, tasks_file.data(text)
    raise TaskError("git's last commit has no tasks.yaml that t3rig can read, to go back to")


def create(
    scheduler: "Scheduler",
    kind: str,
    name: str,
    fields: dict[str, Any],
    copy: str | None = None,
    raises: bool = True,
) -> None:
    """Add a role or workflow with these fields. A `copy` takes everything else from this one."""
    known = {"tasks": ROLE_FIELDS, "workflows": FLOW_FIELDS}.get(kind, ())
    if wrong := sorted(fields.keys() - set(known)):
        raise TaskError(f"{', '.join(wrong)} can't be set here, only in tasks.yaml")
    check_name(name)
    lowest, value = LOWEST, {}
    if copy is not None:
        raw = tasks_file.data(tasks_file.read(scheduler.project.source))
        if (kind, copy) not in entries(raw):
            raise TaskError(f"{copy} isn't in tasks.yaml any more")
        value = dict(entries(raw)[kind, copy])
        if kind == "tasks":
            lowest = lower_mode(scheduler, copy, raw)
    if kind == "tasks":
        for key in ROLE_FIELDS:
            if key in fields:
                given = normal(scheduler.project, f"tasks.{name}.{key}", fields[key])
                if key not in REQUIRED and given == role_field(name, key, None):
                    value.pop(key, None)  # As it is without a line.
                else:
                    value[key] = given
            elif key in REQUIRED and key not in value:
                role_field(name, key, None)  # Says that it's missing.
        order = [*ROLE_FIELDS[:-1], "skills", "instructions"]
    else:
        value |= {"reviews": USUAL_REVIEWS} if "reviews" not in value else {}
        value |= {key: x for key, x in fields.items()}
        steps = value.get("steps")
        check_steps(name, steps, scheduler.project.tasks)
        value["steps"] = list(steps)
        if not value.get("then"):
            value.pop("then", None)
        order = list(FLOW_FIELDS)
    value = {key: value[key] for key in order if key in value}
    plan = Plan(add={(kind, name): value}, lowest={name: lowest})
    save(scheduler, plan, {}, raises)


REQUIRED = ("provider", "instructions")  # Of a role.


def remove(
    scheduler: "Scheduler", kind: str, name: str, version: str = "", agreed: str = ""
) -> None:
    """Take a role or workflow out, and out of everything that names it. `version` is the one that
    the page showed, as `version` gives it."""
    save(scheduler, Plan(remove=[(kind, name)], agreed=agreed), {(kind, name): version}, True)


def bring_back(
    scheduler: "Scheduler",
    kind: str,
    name: str,
    raises: bool = True,
    agreed: str = "",
) -> None:
    """Add a removed role or workflow again, as the last commit has it. A removed workflow that
    follows it comes too, since neither may name one that's missing."""
    text, raw = committed(scheduler)
    old, add = entries(raw), {}
    if (kind, name) not in old:
        raise TaskError(f"git's last commit has no {KINDS.get(kind, kind)} {name} in tasks.yaml")
    entry = kind, name
    while entry in old and entry not in add:
        add[entry] = old[entry]
        entry = "workflows", old[entry].get("then")
        if entry in ours(scheduler.project):
            break
    save(scheduler, Plan(add=add, like=text, agreed=agreed, may_break=True), {}, raises)


def version(entry: Any) -> str:
    """Tells one state of a role or workflow in the file, or of anything else, from another."""
    return hashlib.sha256(json.dumps(entry, sort_keys=True, default=str).encode()).hexdigest()[:16]


def normal(project: Project, name: str, value: Any) -> Any:
    """A new value for one setting, by its own rules."""
    where, _, key = name.rpartition(".")
    item = where.partition(".")[2]
    if name == "max_parallel" or (name == "wake_lead_minutes" and value is not None):
        return positive(value, name)
    if name == "default_workflow" or key == "then":
        return None if value is None else string(value, key or name)
    if name in LOOK:
        return USUAL_LOOK[name] if value is None else look_field(name, value)
    if where.startswith("tasks."):
        if key == "instructions" and isinstance(value, str):
            value = value.replace("\r\n", "\n")
        return role_field(item, key, value)
    if key == "steps":
        return list(check_steps(item, value, project.tasks))
    if key == "reviews" and (type(value) is not int or value < 0):
        check_reviews(value, item, (), {})
    return value


def grafted(project: Project, new: Mapping[str, Any], plan: Plan, there: Project) -> Project:
    """The project with this save, by the rules of tasks.yaml. `there` is the new file, which has
    what's added."""
    tasks, flows = dict(project.tasks), dict(project.workflows)
    both = {"tasks": (tasks, there.tasks), "workflows": (flows, there.workflows)}
    for kind, name in plan.add:
        both[kind][0][name] = both[kind][1][name]
    for kind, name in plan.remove:
        both[kind][0].pop(name, None)
    for name, value in new.items():
        kind, _, item = part(name).partition(".")
        key = name.rpartition(".")[2]
        if name not in TOP:
            value = tuple(value) if key == "steps" else value
            both[kind][0][item] = replace(both[kind][0][item], **{key: value})
    for name, task in tasks.items():
        check_effort(name, task.model, task.effort)
    project = replace(
        project,
        tasks=tasks,
        workflows=flows,
        parallel=new.get("max_parallel", project.parallel),
        wake_lead=new.get("wake_lead_minutes", project.wake_lead),
        default=new.get("default_workflow", project.default),
        look={name: new.get(name, value) for name, value in project.look.items()},
    )
    check_places(project.worktrees, project.parallel)
    check_links(tasks, flows, project.default)
    return project


def save(
    scheduler: "Scheduler",
    plan: Plan,
    seen: Mapping[Any, Any],
    raises: bool,
) -> None:
    """Write this save into tasks.yaml and use it, or refuse it and change nothing."""
    with tasks_file.locked(scheduler.path):
        project = scheduler.project
        path, new = project.source, dict(plan.new)
        for name in new:
            try:
                setting(project, name)
            except KeyError:
                gone = part(name).partition(".")[::2]
                if gone[0] in KINDS and name.rpartition(".")[2] in (*ROLE_FIELDS, *FLOW_FIELDS):
                    raise TaskError(f"{gone[1]} isn't in tasks.yaml any more") from None
                raise TaskError(f"{name} can't be changed here, only in tasks.yaml") from None
        new = {name: normal(project, name, value) for name, value in new.items()}
        if not plan.add and not plan.remove:
            grafted(project, new, plan, project)  # Its own rules first, before the file's.

        text = before = tasks_file.read(path)
        there, raw = parse_project(text, path), tasks_file.data(text)
        asks: list[str] = []
        for name in new:
            try:
                now = setting(there, name)
            except KeyError:
                raise TaskError(f"{name} isn't in tasks.yaml any more") from None
            if now != seen.get(name, setting(project, name)):
                raise ChangedError(name, now)
        for entry in list(plan.remove):
            if not scheduler.polled:
                raise TaskError(
                    "t3rig hasn't read the board yet, so it can't tell which cards have "
                    f"{entry[1]}. Try again once it has"
                )
            if entry not in entries(raw):
                raise TaskError(f"{entry[1]} isn't in tasks.yaml any more")
            if (was := seen.get(entry)) and was != version(entries(raw)[entry]):
                raise TaskError(
                    f"{entry[1]} was changed meanwhile. Load this page again, and remove it then"
                )
            if entry[0] == "tasks" and any(x.tasks.keys() <= {entry[1]} for x in (project, there)):
                raise TaskError(f"{entry[1]} is the only role, and t3rig needs one")
            more = without(there, *entry)
            if more.unordered() != without(project, *entry).unordered():
                raise TaskError(
                    f"What names {entry[1]} was changed in tasks.yaml by hand, which counts from "
                    "t3rig's next start. Remove it then"
                )
            asks += [*more.asks, *cards_with(scheduler, [entry, *more.remove])]
            new |= more.new
            plan.remove += more.remove
        for kind, name in plan.add:
            check_new(kind, name, (project, there))
        # How often its checks may look goes with the steps, since that can be left out.
        for name in [x for x in new if x.endswith(".steps")]:
            flow, reviews = (
                entries(raw)["workflows", tasks_file.place(name)[1]],
                f"{part(name)}.reviews",
            )
            if reviews not in new and "reviews" not in flow:
                new[reviews] = setting(there, reviews)
        wanted = {name: value for name, value in new.items() if value != setting(there, name)}
        steps = {part(name) for name in new if name.endswith(".steps")}
        wanted |= {x: new[x] for x in new if x.endswith(".reviews") and part(x) in steps}
        if wanted or plan.add or plan.remove:
            lines = {name: plan.lines.get(name, value) for name, value in wanted.items()}
            for name, value in wanted.items():
                if name not in plan.lines:
                    lines[name] = as_written(name, value, tasks_file.written(raw, name))
            text = tasks_file.edit(text, lines, plan.add, plan.remove, plan.like)
        after = parse_project(text, path)
        expected = grafted(there, new, plan, after)
        if settings(after) != settings(expected) or skills(after) != skills(expected):
            what = [*wanted, *(name for _, name in (*plan.add, *plan.remove))]
            raise TaskError(f"{', '.join(what)} can't be changed here. Change it in tasks.yaml")
        project = grafted(project, new, plan, after)

        field_of = ""
        for old, now in ((scheduler.project, project), (there, after)):
            for why, setting_name in new_faults(old, now, plan):
                if not plan.may_break:
                    raise SettingError(why, setting_name)
                asks.append(why)
                field_of = field_of or setting_name
        check_modes(scheduler, new, plan, (there, after), raises)
        asks = list(dict.fromkeys(asks))
        if asks and plan.agreed != (agreed := version([before, text, asks])):
            raise AskError(asks, agreed, field_of)
        if text != before:
            tasks_file.replace(path, text)
        scheduler.project = project


def skills(project: Project) -> dict[str, Any]:
    return {name: task.skills for name, task in project.tasks.items()}


def as_written(name: str, value: Any, now: Any) -> Any:
    """What to write for a value: None, so no line, for a role's setting that's as it is without
    one, unless it has a line already."""
    _, _, key = name.rpartition(".")
    if name.startswith("tasks.") and key not in REQUIRED and now is None:
        return None if value == role_field("", key, None) else value
    return value


def check_new(kind: str, name: str, projects: Iterable[Project]) -> None:
    for project in projects:
        for old in {"tasks": project.tasks, "workflows": project.workflows}[kind]:
            if old.casefold() == name.casefold():
                raise SettingError(f"there's a {KINDS[kind]} {old} already", "name")


def new_faults(old: Project, now: Project, plan: Plan) -> list[tuple[str, str]]:
    """The checks whose findings nobody could fix, if this save makes it so: why, and the setting
    it's about."""
    before, found = old.faults(), []
    touched = {tasks_file.place(name)[1] for name in plan.new if name.endswith(".steps")}
    touched |= {name for kind, name in plan.add if kind == "workflows"}
    for (flow, check), why in now.faults().items():
        if (flow, check) not in before or flow in touched:
            role = f"tasks.{check}.returns_to"
            found.append((why, role if role in plan.new else f"workflows.{flow}.steps"))
    return found


def lower_mode(scheduler: "Scheduler", name: str, raw: dict[str, Any]) -> str:
    """The lower one of a role's modes in use and in the file."""
    used = scheduler.project.tasks.get(name)
    modes = [entries(raw)["tasks", name].get("mode", LOWEST), used.mode if used else LOWEST]
    return min((x for x in modes if x in ACCESS_LEVELS), key=ACCESS_LEVELS.index, default=LOWEST)


def check_modes(
    scheduler: "Scheduler",
    new: Mapping[str, Any],
    plan: Plan,
    files: tuple[Project, Project],
    raises: bool,
) -> None:
    """A role may do more only up to the level of the T3 sign-in, and only from the computer t3rig
    runs on, whichever way it would get there."""
    there, after = files
    level = ACCESS_LEVELS.index
    for name, task in after.tasks.items():
        added = ("tasks", name) in plan.add
        if not added and f"tasks.{name}.mode" not in new:
            continue
        old = plan.lowest.get(name, LOWEST)
        if not added:
            old = min(scheduler.project.tasks[name].mode, there.tasks[name].mode, key=level)
        raised, setting = level(task.mode) > level(old), f"tasks.{name}.mode"
        if raised and not raises:
            raise SettingError(
                f"{name}: a role can only be allowed more, here {task.mode}, on the computer t3rig "
                "runs on, not from a paired device",
                setting,
            )
        if not raised and (not added or task.mode == LOWEST):
            continue
        sign_in = read_sign_in()
        if not sign_in.access:
            raise SettingError(
                f"{name}: no role can be allowed more now, because it isn't known what the T3 "
                f"sign-in allows. {sign_in.problem}. Run `t3rig login --access {task.mode}` in a "
                "terminal first",
                setting,
            )
        if level(task.mode) > level(sign_in.access):
            raise SettingError(
                f"{name}: {task.mode} is more than the T3 sign-in allows, which is "
                f"{sign_in.access}. Run `t3rig login --access {task.mode}` in a terminal first",
                setting,
            )


@dataclass
class Without:
    """What else changes in tasks.yaml when a role or workflow is removed."""

    new: dict[str, Any] = field(default_factory=dict)
    remove: list[Entry] = field(default_factory=list)
    asks: list[str] = field(default_factory=list)

    def unordered(self) -> tuple[Any, ...]:
        """To compare two. One that was brought back is last in use, but not in the file."""
        return self.new, set(self.remove), set(self.asks)


def without(project: Project, kind: str, name: str) -> Without:
    """What names this role or workflow, and how it goes on without it."""
    found, gone = Without(), {name} if kind == "workflows" else set()
    if kind == "tasks":
        for role, task in project.tasks.items():
            if task.returns_to == name:
                found.new[f"tasks.{role}.returns_to"] = None
                found.asks.append(f"The role {role} sends work back to it, and won't be a check")
        for flow, x in project.workflows.items():
            if name not in x.steps:
                continue
            steps = [step for step in x.steps if step != name]
            if not steps:
                gone.add(flow)
                found.remove.append(("workflows", flow))
                found.asks.append(f"The workflow {flow} has no other step, so it's removed too")
                continue
            found.new[f"workflows.{flow}.steps"] = steps
            found.asks.append(f"The workflow {flow} loses this step")
            if not x.reviews and all(
                project.tasks[s].returns_to not in (None, name) for s in steps
            ):
                found.new[f"workflows.{flow}.reviews"] = USUAL_REVIEWS  # Or no step would run.
                found.asks.append(
                    f"Only checks are left in the workflow {flow}, so they run again, with "
                    f"{USUAL_REVIEWS} as its review rounds"
                )
        if name == "paper":
            found.asks.append("Nobody writes the daily paper any more")
    for flow, x in project.workflows.items():
        if x.then in gone and flow not in gone:
            found.new[f"workflows.{flow}.then"] = None
            found.asks.append(f"Nothing follows the workflow {flow} any more, instead of {x.then}")
    if project.default in gone:
        found.new["default_workflow"] = None
        found.asks.append(
            "Cards without a tag have no workflow any more, and stop until they get one"
        )
    return found


def cards_with(scheduler: "Scheduler", gone: list[Entry]) -> list[str]:
    """What removing these roles and workflows means for the open cards that have them."""
    asks: list[str] = []
    roles = {name for kind, name in gone if kind == "tasks"}
    tags, at_work, later = {tag_of(*entry) for entry in gone}, [], []
    for card_id, run in list(scheduler.runs.items()):
        if "live" in run:
            continue
        if roles & set(run["steps"]) or f"workflow::{run['follows']}" in tags:
            later.append(card_id)
        elif run["choice"] in tags:
            at_work.append(card_id)
    cards = {
        card.id: tags & card.labels
        for card in list(scheduler.cards.values())
        if tags & card.labels
        and (card.state != "done" or card.conflict)
        and card.id not in (*at_work, *later)
    }
    if at_work:
        asks.append(f"At work, and go on with the steps they started with: {refs(at_work)}")
    if later:
        asks.append(f"At work, and will stop in Needs answer if they still need it: {refs(later)}")
    if cards:
        had = " or ".join(sorted(set().union(*cards.values())))
        asks.append(
            f"Open with the tag {had}, and will stop until they get another: {refs(list(cards))}"
        )
    return asks


def refs(cards: list[str]) -> str:
    return ", ".join(card_ref(card) for card in sorted(cards, key=lambda x: (len(x), x)))


def tag_of(kind: str, name: str) -> str:
    """The label that gives a card this role or workflow."""
    return f"{'task' if kind == 'tasks' else 'workflow'}::{name}"


def view(scheduler: "Scheduler") -> dict[str, Any]:
    """What the pages show: each setting with its value in use, in tasks.yaml and in git, and what
    isn't in git yet."""
    project = scheduler.project
    used, found, problem, raw, git, on_disk = settings(project), {}, "", {}, None, None
    try:
        text = tasks_file.read(project.source)
        on_disk = parse_project(text, project.source)
        found["file"], raw = settings(on_disk), tasks_file.data(text)
        if (old := tasks_file.committed(project.source, project.cwd)) is not None:
            found["git"], git = tasks_file.values(old), old
    except TaskError as error:  # Without git's, if that one is from another version of t3rig.
        problem = "" if "file" in found else str(error)
    on_file, in_git = found.get("file", used), found.get("git", {})
    new = {x for x in entries(raw) if x not in entries(git)} if git is not None else set()
    return {
        "problem": problem,
        "settings": {
            name: {
                "value": value,
                "file": on_file.get(name),
                "gone": name not in on_file,
                "differs": name in on_file and on_file[name] != value,
                "git": in_git.get(name),
                "uncommitted": name in on_file and name in in_git and on_file[name] != in_git[name],
            }
            for name, value in used.items()
        },
        "tasks": project.tasks,
        "workflows": project.workflows,
        "default": project.default,
        "new": new,
        "versions": {entry: version(value) for entry, value in entries(raw).items()},
        "only_in_file": [x for x in entries(raw) if x not in ours(project)],
        "faults": {flow: why for (flow, _), why in reversed(project.faults().items())},
        "changes": differences(git, raw, in_git, tasks_file.values(raw))
        if git is not None and raw
        else None,
        "suggested": {
            f"{field}-{provider}": sorted(
                {
                    str(value)
                    for source in (used, on_file, in_git)
                    for name, task in project.tasks.items()
                    if task.provider == provider and (value := source.get(f"tasks.{name}.{field}"))
                }
            )
            for field in ("model", "effort")
            for provider in PROVIDERS
        },
    }


def ours(project: Project) -> set[Entry]:
    """The roles and workflows in use."""
    found = {"tasks": project.tasks, "workflows": project.workflows}
    return {(kind, name) for kind, names in found.items() for name in names}


def differences(
    git: dict[str, Any], raw: dict[str, Any], old: dict[str, Any], now: dict[str, Any]
) -> dict[str, list[Any]]:
    """What tasks.yaml has and the last commit doesn't: the changed settings with both values, the
    new and the removed roles and workflows, and what was changed by hand and has no button."""
    one, two = entries(git), entries(raw)
    return {
        "fields": [
            {"name": name, "git": old[name], "file": value}
            for name, value in now.items()
            if name in old and old[name] != value
        ],
        "new": [entry for entry in two if entry not in one],
        "removed": [entry for entry in one if entry not in two],
        "others": tasks_file.by_hand(git, raw),
    }
