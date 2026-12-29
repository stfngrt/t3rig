"""The everyday settings, which t3rig's page can change. A change is written into tasks.yaml and
counts at once. An older t3rig kept them in a file of their own beside the state, which is moved
into tasks.yaml at the start."""

import json
import os
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from t3rig import tasks_file
from t3rig.project import (
    Project,
    check_effort,
    check_places,
    check_reviews,
    parse_project,
    positive,
    string,
)
from t3rig.tasks_file import part
from t3rig.threads import TaskError

if TYPE_CHECKING:
    from t3rig.scheduler import Scheduler


def settings_file(state: Path) -> Path:
    return state.with_suffix(".settings.json")


def read_changes(state: Path) -> dict[str, Any] | None:
    """What was changed on this machine, by the setting's name as in `settings`. None if the file is
    damaged. Never fails."""
    try:
        found = json.loads(settings_file(state).read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


def settings(project: Project) -> dict[str, Any]:
    """Every setting that can be changed, by its place in tasks.yaml. None if it's left out."""
    found = {"max_parallel": project.parallel, "wake_lead_minutes": project.wake_lead}
    for name, task in project.tasks.items():
        found |= {f"tasks.{name}.model": task.model, f"tasks.{name}.effort": task.effort}
    for name, flow in project.workflows.items():
        if project.has_checks(flow):
            found[f"workflows.{name}.reviews"] = flow.reviews
    return found


def old_name(name: str) -> str:
    """What an older t3rig kept a workflow's `reviews` as. The other settings have no old name."""
    where, _, key = name.rpartition(".")
    return f"{where}.max_review_rounds" if key == "reviews" else ""


def counting(project: Project) -> dict[str, str]:
    """The settings an older t3rig may have kept that still count, with their names of today."""
    names = {old_name(name): name for name in settings(project)}
    return {
        old: name
        for old, name in names.items()
        if old and project.workflows[part(name).partition(".")[2]].old_rounds
    }


def with_part(project: Project, where: str, new: dict[str, Any]) -> Project:
    """The project with these settings of one part, by the rules of tasks.yaml."""
    if where == "max_parallel":
        parallel = positive(new[where], where)
        check_places(project.worktrees, parallel)
        return replace(project, parallel=parallel)
    if where == "wake_lead_minutes":
        minutes = new[where]
        return replace(project, wake_lead=None if minutes is None else positive(minutes, where))
    kind, _, name = where.partition(".")
    fields = {key.rpartition(".")[2]: value for key, value in new.items()}
    if kind == "workflows":
        flow = project.workflows[name]
        if "reviews" in fields:
            reviews = fields["reviews"]
        else:
            reviews = positive(fields["max_review_rounds"], "max_review_rounds")
        reviews = check_reviews(reviews, name, flow.steps, project.tasks)
        flows = project.workflows | {name: replace(flow, reviews=reviews, old_rounds=False)}
        return replace(project, workflows=flows)
    fields = {key: None if value is None else string(value, key) for key, value in fields.items()}
    task = replace(project.tasks[name], **fields)
    check_effort(name, task.model, task.effort)
    return replace(project, tasks=project.tasks | {name: task})


def with_changes(project: Project, changes: dict[str, Any]) -> tuple[Project, dict[str, str]]:
    """The project with these changes, and why the ones that break a rule are left out, by part. One
    for a step or workflow that's gone, or for any other setting, is ignored."""
    problems: dict[str, str] = {}
    parts: dict[str, dict[str, Any]] = {}
    for name in (settings(project).keys() | counting(project).keys()) & changes.keys():
        parts.setdefault(part(name), {})[name] = changes[name]
    for where, new in parts.items():
        try:
            project = with_part(project, where, new)
        except TaskError as error:
            problems[where] = str(error)
    return project, problems


def current(project: Project, state: Path) -> Project:
    """The project with what an older t3rig keeps in its own file, until that's moved."""
    changes = read_changes(state)
    return with_changes(project, changes)[0] if changes else project


def moved_file(state: Path) -> Path:
    return state.with_suffix(".settings.moved.json")


def move(project: Project, state: Path) -> tuple[Project, str, list[str]]:
    """Write what an older t3rig kept in its own file into tasks.yaml, once, and rename that file.
    Returns the project with it, why it couldn't be written, and what to log. If it couldn't, the
    file stays and goes on counting."""
    with tasks_file.locked(state):
        return _move(project, state)


def _move(project: Project, state: Path) -> tuple[Project, str, list[str]]:
    if not settings_file(state).exists():
        return project, "", []
    changes, log = read_changes(state), []
    if changes is None:
        log.append("The file with the settings changed on the page can't be read, so it's left out")
        changes = {}
    try:
        text = tasks_file.read(project.source)
        on_file = parse_project(text, project.source)
        known = settings(on_file)
        used, problems = with_changes(on_file, changes)
        wanted = {name: x for name, x in settings(used).items() if x != known[name]}
        if wanted:
            tasks_file.replace(project.source, checked(text, wanted, wanted, project.source))
            log.append(f"Written into tasks.yaml: {listed(wanted)}")
        os.replace(settings_file(state), moved_file(state))
    except (TaskError, OSError) as error:
        why = str(error)
        return project, why, [f"The settings changed on the page aren't in tasks.yaml yet: {why}"]
    for name, value in changes.items():
        now = counting(on_file).get(name, name)
        if now not in known:
            log.append(f"Left out, because it doesn't count any more: {listed({name: value})}")
        elif part(now) in problems:
            log.append(f"Left out: {listed({name: value})}. {problems[part(now)]}")
    return with_changes(project, changes)[0], "", log


def listed(values: Mapping[str, Any]) -> str:
    return ", ".join(f"{name} is {shown(value)}" for name, value in values.items())


def shown(value: Any) -> str:
    return "left out" if value is None else str(value)


def checked(text: str, lines: Mapping[str, Any], wanted: Mapping[str, Any], path: Path) -> str:
    """The text of tasks.yaml with these lines, if it keeps all the rules and only the wanted
    values are new."""
    before = settings(parse_project(text, path))
    new = tasks_file.edit(text, lines)
    if settings(parse_project(new, path)) != before | wanted:
        raise TaskError(f"{', '.join(wanted)} can't be changed here. Change it in tasks.yaml")
    return new


def change(
    scheduler: "Scheduler", new: dict[str, Any], seen: Mapping[str, Any] | None = None
) -> None:
    """Save these settings in tasks.yaml, all or none, and use them from now on. `seen` has what the
    page showed as the file's values. Without it, they must be the ones in use."""
    save(scheduler, new, {}, seen or {})


def go_back(scheduler: "Scheduler", name: str, seen: Mapping[str, Any] | None = None) -> None:
    """Give a setting the value of the last commit."""
    project = scheduler.configured
    found = tasks_file.committed(project.source, project.cwd)
    if found is None or name not in (values := tasks_file.values(found)):
        raise TaskError(f"git's last commit has no {name} in tasks.yaml to go back to")
    save(scheduler, {name: values[name]}, {name: tasks_file.written(found, name)}, seen or {})


def save(
    scheduler: "Scheduler", new: dict[str, Any], lines: dict[str, Any], seen: Mapping[str, Any]
) -> None:
    """`lines` has what to write if that isn't the value itself: None takes the line out."""
    with tasks_file.locked(scheduler.path):
        settle(scheduler)
        project = scheduler.configured
        path, used = project.source, settings(project)
        if wrong := sorted(new.keys() - used.keys()):
            raise TaskError(f"{', '.join(wrong)} can't be changed here, only in tasks.yaml")
        parts: dict[str, dict[str, Any]] = {}
        for name in new:
            parts.setdefault(part(name), {})[name] = new[name]
        for where, fields in parts.items():
            project = with_part(project, where, fields)
        new = {name: settings(project)[name] for name in used if name in new}

        text = tasks_file.read(path)
        there = settings(parse_project(text, path))
        for name in new:
            if name not in there:
                raise TaskError(f"{name} isn't in tasks.yaml any more")
            if there[name] != seen.get(name, used[name]):
                raise TaskError(
                    f"tasks.yaml was changed meanwhile: {listed({name: there[name]})} there. Look "
                    "at the Settings page again, and save once more if you still want to"
                )
        wanted = {name: value for name, value in new.items() if value != there[name]}
        if wanted:
            lines = {name: lines.get(name, value) for name, value in wanted.items()}
            tasks_file.replace(path, checked(text, lines, wanted, path))
        scheduler.configured = project


def settle(scheduler: "Scheduler") -> None:
    """Try `move` again if it didn't work at the start: one place for settings, before a new one."""
    project, why, log = _move(scheduler.configured, scheduler.path)
    if why:
        raise TaskError(why)
    for line in log:
        scheduler.out(line)
    scheduler.configured, scheduler.unmoved = project, ""


def view(scheduler: "Scheduler") -> dict[str, Any]:
    """What the page shows: each setting with its value in use, in tasks.yaml and in git."""
    project = scheduler.project
    used, found, problem = settings(project), {}, ""
    try:
        text = tasks_file.read(project.source)
        found["file"] = settings(parse_project(text, project.source))
        if raw := tasks_file.committed(project.source, project.cwd):
            found["git"] = tasks_file.values(raw)
    except TaskError as error:  # Without git's, if that one is from another version of t3rig.
        problem = "" if "file" in found else str(error)
    on_file, in_git = found.get("file", used), found.get("git", {})
    return {
        "problem": problem,
        "unmoved": scheduler.unmoved,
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
            for provider in {task.provider for task in project.tasks.values()}
        },
    }
