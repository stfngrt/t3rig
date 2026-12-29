"""The everyday settings, which t3rig's page can change without touching tasks.yaml. The changes are
a file of their own beside the state, read each time a setting is used, so they count at once."""

import json
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

from t3rig.project import Project, check_effort, check_places, check_reviews, positive, string
from t3rig.state import save_state
from t3rig.threads import TaskError

UNREADABLE = "The file with the changes made here can't be read, so t3rig uses tasks.yaml."
_writing = threading.Lock()  # The page's requests run side by side.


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


def part(name: str) -> str:
    """What a setting is checked with: a step's model and effort belong together."""
    return name.rpartition(".")[0] or name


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
        flows = project.workflows | {name: replace(flow, reviews=reviews)}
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
    """The project as tasks.yaml has it, with what was changed on this machine."""
    changes = read_changes(state)
    return with_changes(project, changes)[0] if changes else project


def change(project: Project, state: Path, new: dict[str, Any]) -> None:
    """Keep these changes, all or none. One that's the same as in `project`, which is as tasks.yaml
    has it, isn't kept."""
    known = settings(project)
    if wrong := sorted(new.keys() - known.keys()):
        raise TaskError(f"{', '.join(wrong)} can't be changed here, only in tasks.yaml")
    with _writing:
        changes = (read_changes(state) or {}) | new
        problems = with_changes(project, changes)[1]
        if found := [problems[where] for where in sorted(map(part, new)) if where in problems]:
            raise TaskError(found[0])
        new = {
            name: value.strip() if isinstance(value, str) else value for name, value in new.items()
        }
        same = {name for name, value in new.items() if value == known[name]}
        gone = same | {old_name(name) for name in new}
        save_state(
            settings_file(state),
            {name: value for name, value in (changes | new).items() if name not in gone},
        )


def go_back(project: Project, state: Path, name: str) -> None:
    """Use tasks.yaml again for this setting."""
    if name not in settings(project):
        raise TaskError(f"{name} can't be changed here, only in tasks.yaml")
    with _writing:
        changes = read_changes(state) or {}
        before = with_changes(project, changes)[1]
        changes.pop(name, None)
        changes.pop(old_name(name), None)
        after = with_changes(project, changes)[1]
        if part(name) in after.keys() - before.keys():
            raise TaskError(after[part(name)])
        save_state(settings_file(state), changes)


def view(project: Project, state: Path) -> dict[str, Any]:
    """What the page shows: each setting with its value in use and in tasks.yaml."""
    changes = read_changes(state)
    used, problems = with_changes(project, changes or {})
    values = settings(used)
    changed = {counting(project).get(name, name) for name in changes or {}}
    return {
        "problem": UNREADABLE if changes is None else "",
        "settings": {
            name: {
                "value": values[name],
                "original": original,
                "changed": name in changed,
                "problem": problems.get(part(name), "") if name in changed else "",
            }
            for name, original in settings(project).items()
        },
        "tasks": project.tasks,
        "workflows": project.workflows,
        "suggested": {
            f"{field}-{provider}": sorted(
                {
                    value
                    for source in (project, used)
                    for task in source.tasks.values()
                    if task.provider == provider and (value := getattr(task, field))
                }
            )
            for field in ("model", "effort")
            for provider in {task.provider for task in project.tasks.values()}
        },
    }
