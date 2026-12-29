"""Bring the project's main folder to a newer commit and back, with the changes in its tasks.yaml
that aren't committed, such as those from the Settings page.

Before anything changes, a record beside the state has the file as it was, and what it has to be at
each commit the folder can end up at. So a stop at any moment loses nothing: `finish` writes the
right one. The record also lets `restore` bring back the version before."""

import json
import subprocess
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

from t3rig import tasks_file
from t3rig.project import parse_project
from t3rig.settings import (
    KINDS,
    counting,
    everyday,
    listed,
    old_name,
    settings,
    settings_file,
    shown,
    with_changes,
)
from t3rig.tasks_file import (
    Entry,
    by_hand,
    checks_of,
    comparable,
    data,
    edit,
    entries,
    in_git,
    locked,
    part,
    place,
    read,
    values,
    write,
)
from t3rig.threads import TaskError
from t3rig.worktrees import _git


def record_file(state: Path) -> Path:
    return state.with_suffix(".folder.json")


def replaced_file(state: Path) -> Path:
    """The last tasks.yaml that t3rig replaced with another one, for a person."""
    return state.with_suffix(".replaced.yaml")


def load(state: Path) -> dict[str, Any]:
    try:
        return json.loads(record_file(state).read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise TaskError(f"can't read {record_file(state)}: {error}") from error


def keep(state: Path, record: dict[str, Any]) -> None:
    write(record_file(state), json.dumps(record, indent=2).encode())


def head(main: Path) -> str:
    return _git(main, "rev-parse", "HEAD") or ""


def text_of(path: Path) -> str | None:
    """A file's text, or None if there's none."""
    return read(path) if path.exists() else None


def statuses(main: Path) -> list[str] | None:
    """What git says has changed: two letters, a space and the path from the repository's top."""
    command = ["git", "-C", str(main), "status", "--porcelain", "-z"]
    result = subprocess.run(command, capture_output=True, text=True, errors="surrogateescape")
    return result.stdout.split("\0")[:-1] if result.returncode == 0 else None


def edited(name: str) -> set[str]:
    """How `statuses` has a file that was only edited, whether it's staged or not."""
    return {f"{how} {name}" for how in (" M", "M ", "MM")}


def dirty(main: Path, path: Path | None) -> bool | None:
    """Whether anything but tasks.yaml has changes that aren't committed. None if git can't tell."""
    found, place = statuses(main), path and in_git(path, main)
    if found is None:
        return None
    mine: set[str] = set()
    if place:
        left = tasks_file.beside(Path(place[1])).as_posix()  # From a crash while it was written.
        mine = edited(place[1]) | {f"?? {left}"}
    return bool(set(found) - mine)


# Forwards.


def merge(
    main: Path, path: Path | None, state: Path, target: str, before: str
) -> tuple[str | None, list[str]]:
    """Fast-forward the main folder to the commit `target`. `before` is the one that `restore` may
    go back to. Returns why it didn't work, or None, and what the lead should know."""
    with locked(state):
        finish(state)
        previous, now = load(state), head(main)
        old = previous
        if path is None:
            return (None if forward(main, target) else NOT_FORWARD), []
        goes_on = bool(old) and (old["before"], old["after"]) == (before, now)
        if goes_on and now == target:
            return None, old["notes"]  # Done already, before a stop or a command that failed.
        own, place, notes, pending = read(path), in_git(path, main), [], False
        result: str | None = own
        if place and now != target:
            top, name = place
            merged = tasks_file.blob(top, target, name)
            changed = bool(edited(name) & set(statuses(main) or []))
            if changed:
                startable(own, tasks_file.blob(top, "HEAD", name) or "", path)
            if merged != tasks_file.blob(top, "HEAD", name):
                result = merged
                pending = changed
            if pending:
                if merged is None:
                    raise TaskError(
                        "the merge removes tasks.yaml, which has changes that aren't committed"
                    )
                committed = tasks_file.blob(top, "HEAD", name) or ""
                there = at_commit(top, target)
                result, notes = combine(committed, own, merged, path, there, replaced_file(state))
        record = {
            "main": str(main),
            "path": str(path),
            "before": before,
            "after": target,
            "old": own,
            "mode": path.stat().st_mode & 0o7777,
            "settings": text_of(settings_file(state)),
            "older": False,
            "result": result,
            "notes": notes,
        }
        if place and now != before:
            # An earlier try got here. What to go back to stays, with what was saved since.
            if goes_on:
                record |= {"mode": old["mode"], "notes": old["notes"] + notes}
            else:
                texts = [tasks_file.blob(place[0], x, place[1]) or own for x in (before, "HEAD")]
                old = record | {"old": texts[0], "result": texts[1]}
            unmoved = text_of(settings_file(state))
            earlier = as_before(old, own, unmoved, at_commit(place[0], before))
            record |= {"old": earlier[0], "settings": earlier[1]}
            record["notes"] += earlier[2]
        if pending:
            write(replaced_file(state), own.encode())
            record["pending"] = {now: {str(path): own}, target: {str(path): result}}
        keep(state, record)
        if pending:
            _git(place[0], "checkout", "--quiet", "HEAD", "--", place[1])
        try:
            worked = forward(main, target)
        finally:
            finish(state)
        if not worked:
            keep(state, previous) if previous else record_file(state).unlink()
            return NOT_FORWARD, []
        return None, record["notes"]


def entry_of(name: str) -> Entry:
    """The role or workflow that a setting is of."""
    kind, _, item = part(name).partition(".")
    return kind, item


def startable(own: str, committed: str, path: Path) -> None:
    """Fails if t3rig couldn't start with a tasks.yaml that was changed by hand: going live may
    restart it. Not if the committed one breaks a rule too, maybe only for this version."""
    try:
        parse_project(own, path)
    except TaskError as error:
        with suppress(TaskError):
            parse_project(committed, path)
            committed = ""
        if not committed:
            raise TaskError(
                f"tasks.yaml has changes that aren't committed, and t3rig can't use it: {error}"
            ) from error


NOT_FORWARD = "it couldn't be fast-forwarded"


def forward(main: Path, target: str) -> bool:
    return _git(main, "merge", "--ff-only", "--quiet", target) is not None


def at_commit(top: Path, commit: str) -> Callable[[Path], bool]:
    """Whether a file or folder will be there at this commit: in it, or on disk and not in git."""

    def there(path: Path) -> bool:
        if path == top.resolve() or not path.is_relative_to(top.resolve()):
            return path.exists()
        name = path.relative_to(top.resolve()).as_posix()
        if _git(top, "cat-file", "-e", f"{commit}:{name}") is not None:
            return True
        return path.exists() and _git(top, "cat-file", "-e", f"HEAD:{name}") is None

    return there


def combine(
    committed: str,
    own: str,
    merged: str,
    path: Path,
    there: Callable[[Path], bool],
    saved: Path,
) -> tuple[str, list[str]]:
    """The merged tasks.yaml with the settings that differ from the last commit, and what the lead
    should know. Fails if something else differs, since that would be lost."""
    raw = [data(text) for text in (committed, own, merged)]
    before, mine, new = map(values, raw)
    if found := [x for x in by_hand(raw[0], raw[1]) if x in by_hand(raw[1], raw[2])]:
        more = f" and {len(found) - 5} more" if len(found) > 5 else ""
        raise TaskError(
            "the merge changes tasks.yaml, which also has changes that aren't committed and that "
            f"aren't settings of the page: {', '.join(found[:5])}{more}. Commit them or take them "
            "out"
        )
    old, own_entries, there_now = map(entries, raw)
    add = {x: value for x, value in own_entries.items() if x not in old}
    remove = [x for x in old if x not in own_entries]
    changed = [
        name
        for name in mine
        if entry_of(name) not in add and (name not in before or mine[name] != before[name])
    ]
    notes = []
    for kind, name in list(add):
        # One that the page removed isn't the merge's, such as `ui` when it's `UI` now.
        same = [x for x in there_now if (x[0], x[1].casefold()) == (kind, name.casefold())]
        for x in [x for x in same if x not in remove]:
            if x[1] != name or comparable({kind: {name: add[kind, name]}}) != comparable(
                {kind: {name: there_now[x]}}
            ):
                raise TaskError(
                    f"the merge adds the {KINDS[kind]} {x[1]}, and the page has added another one "
                    "with that name. Remove the page's, or give it another name by copying it"
                )
            add.pop((kind, name))
    for x in [x for x in remove if there_now.get(x, old[x]) != old[x]]:
        notes.append(
            f"The merge changed the {KINDS[x[0]]} {x[1]}, which was removed on the page, so it "
            "stays removed."
        )

    def belongs(name: str) -> bool:
        """Whether the merge still has what this setting is of. A workflow has a number of reviews
        if it has checks, as it may only have with the page's steps, or if the page's has none."""
        if name not in new or not name.endswith(".reviews"):
            return name in new
        flow = place(name)[1]
        kept = f"{part(name)}.steps" in changed or not checks_of(raw[1], flow)
        return kept or bool(checks_of(raw[2], flow))

    if gone := [name for name in changed if not belongs(name)]:
        was = listed({name: mine[name] for name in gone})
        notes.append(
            f"The merge took out what these settings belong to, so they're left out: {was}."
        )
    lines = {}
    for name in changed:
        if name in gone or mine[name] == new.get(name):
            continue
        lines[name] = tasks_file.written(raw[1], name)
        if name in new and new[name] != before.get(name):
            notes.append(
                "The page and the merge both changed a setting in tasks.yaml, and the page's value "
                f"stays: {listed({name: mine[name]})}, and the merge's is {shown(new[name])}."
            )
    left = [x for x in remove if x in there_now]
    result = edit(merged, lines, add, left, own) if lines or add or left else merged
    try:
        parse_project(result, path, there)
    except TaskError as error:
        try:
            parse_project(merged, path, there)
        except TaskError:
            pass  # Alone it breaks one too, maybe only for this version. The new one will see.
        else:
            raise TaskError(
                f"the merged tasks.yaml with the settings from the page breaks a rule: {error}"
            ) from error
    kept = {name: tasks_file.written(raw[1], name) for name in changed}
    added = {x: value for x, value in own_entries.items() if x not in old}
    same = False
    with suppress(TaskError):
        same = sorted(edit(committed, kept, added, remove, own).splitlines()) == sorted(
            own.splitlines()
        )
    if not same:
        notes.append(
            "Comments or the layout of tasks.yaml differed from the last commit's, and the merge's "
            f"replaced them. The file from before is {saved.name}, beside t3rig's state."
        )
    return result, notes


# After a stop.


def finish(state: Path) -> None:
    """Carry an update on that a stop interrupted: write the files that belong to the commit the
    folder is at. Hold the lock."""
    record = load(state)
    if not (pending := record.get("pending")):
        return
    if not (now := head(Path(record["main"]))):
        raise TaskError(f"git can't read {record['main']}, where an update was interrupted")
    files = pending.get(now)
    if files is None:
        print(
            "t3rig was stopped while it updated the main folder, which has changed since. The "
            f"tasks.yaml from before is {replaced_file(state)}",
            flush=True,
        )
    for file, text in (files or {}).items():
        path, own = Path(file), file == record["path"]
        mode = record["mode"] if own else 0o600
        if text is None:
            path.unlink(missing_ok=True)
        elif not path.exists() or (path.read_bytes(), path.stat().st_mode & 0o7777) != (
            text.encode(),
            mode,
        ):
            write(path, text.encode(), mode)
    del record["pending"]
    keep(state, record)


def finish_all(path: Path, folder: Path) -> None:
    """`finish` for the project whose tasks.yaml this is, before anything is read from it: which
    state file is its own is only known from there. `folder` has all of t3rig's state."""
    for file in folder.glob("*.folder.json"):
        state = file.with_name(file.name.removesuffix(".folder.json") + ".json")
        with locked(state):
            record: dict[str, Any] = {}
            with suppress(TaskError):  # A damaged one is said when it's needed.
                record = load(state)
            if record and Path(record["path"]).resolve() == path.resolve():
                finish(state)


# Back.


def note_older(main: Path, state: Path, before: str, after: str) -> None:
    """Record what an older t3rig, which has no such record, went live from. It kept its settings in
    a file of its own, which the new version is about to move, and changed no tasks.yaml."""
    path = main / "tasks.yaml"
    with locked(state):
        if (place := in_git(path, main)) is None:
            raise TaskError("the last commit has no tasks.yaml in the main folder")
        old = tasks_file.blob(place[0], before, place[1])
        record = {
            "main": str(main),
            "path": str(path),
            "before": before,
            "after": after,
            "old": old,
            "mode": path.stat().st_mode & 0o7777,
            "settings": text_of(settings_file(state)),
            "older": True,
            "result": read(path),
            "notes": [],
        }
        keep(state, record)


def restore(main: Path, state: Path, before: str) -> list[str]:
    """Bring the main folder back to the commit `before`, with tasks.yaml as it was, and with the
    settings that were saved since. t3rig mustn't be running. Returns what the lead should know."""
    with locked(state):
        finish(state)
        record = load(state)
        if not record or record["before"] != before:
            reset(main, before)
            return []
        path, own, now = Path(record["path"]), None, head(main)
        if (place := in_git(path, main)) is None:  # Then no merge changes it, so neither does this.
            reset(main, before)
            record_file(state).unlink()
            return []
        if path.exists():
            write(replaced_file(state), path.read_bytes())
            with suppress(TaskError):
                own = read(path)
        there = at_commit(place[0], before)
        beside, unmoved = str(settings_file(state)), text_of(settings_file(state))
        old, separate, notes = as_before(record, own, unmoved, there, replaced_file(state))
        here = {beside: unmoved} | ({str(path): own} if own else {})
        # In this order, as it can be the same commit.
        pending = {now: here} | {before: {str(path): old, beside: separate}}
        keep(state, record | {"pending": pending})
        try:
            if separate is not None:
                # Before the reset: after a stop, an older t3rig may start next, which reads this
                # file and doesn't know `finish`. That takes it away if the reset fails.
                write(settings_file(state), separate.encode())
            run_git(place[0], "checkout", "--quiet", "HEAD", "--", place[1])
            reset(main, before)
        finally:
            finish(state)
        record_file(state).unlink()
        return notes


def reset(main: Path, commit: str) -> None:
    run_git(main, "reset", "--quiet", "--keep", commit)


def run_git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True)


def as_before(
    record: dict[str, Any],
    own: str | None,
    unmoved: str | None,
    there: Callable[[Path], bool],
    saved: Path | None = None,
) -> tuple[str, str | None, list[str]]:
    """The tasks.yaml from before the update and the older t3rig's file of settings, with what was
    saved on the page since, and what the lead should know. `own` is the file as it is now, or None
    if it can't be read. `unmoved` is the older t3rig's file, if it's still there."""
    old, separate, notes = record["old"], record["settings"], []
    if saved:
        where = f"The file from after the merge is {saved.name}, beside t3rig's state."
    try:
        after, now = data(record["result"] or ""), data(own or "")
        since = dict(changed_since(record, after, values(now), unmoved))
        if saved and by_hand(after, now):
            notes.append(
                f"Changes made by hand in tasks.yaml after the merge were taken out. {where}"
            )
    except TaskError:
        if saved:
            notes.append(
                f"tasks.yaml couldn't be read, so changes since the merge are out. {where}"
            )
        return old, separate, notes
    path = Path(record["path"])
    # Each of these alone: what it is, the settings, the added and the removed.
    steps: list[tuple[str, dict[str, Any], dict[Entry, Any], list[Entry]]] = []
    for x, value in entries(now).items():
        if x not in entries(after):
            steps.append((f"the new {KINDS[x[0]]} {x[1]}", {}, {x: value}, []))
    parts: dict[str, dict[str, Any]] = {}
    for name, value in since.items():
        parts.setdefault(part(name), {})[name] = value
    steps += [(listed(new), new, {}, []) for new in parts.values()]
    for x in entries(after):
        if x not in entries(now) and x in entries(data(old)):
            steps.append((f"{x[1]} is removed", {}, {}, [x]))

    def saved_since(text: str, several: list) -> str:
        new = {name: tasks_file.written(now, name) for step in several for name in step[1]}
        add = {x: value for step in several for x, value in step[2].items()}
        text = edit(text, new, add, [x for step in several for x in step[3]], own or "")
        parse_project(text, path, there)
        return text

    if not record["older"] and separate is None:
        with suppress(TaskError):  # All at once, as one may need another.
            return saved_since(old, steps) if steps else old, separate, notes
    why: dict[str, TaskError] = {}
    left = steps
    while left:
        todo, left = left, []
        for step in todo:
            try:
                if record["older"] or separate is not None:  # There, these win over tasks.yaml.
                    if not step[1]:
                        raise TaskError("An older t3rig keeps only settings beside its state")
                    separate = with_separate(old, separate, step[1], path, there)
                else:
                    old = saved_since(old, [step])
            except TaskError as error:
                why[step[0]] = error
                left.append(step)
        if len(left) == len(todo):
            break  # None of these fits, also with the others.
    for step in left:
        notes.append(
            f"Saved after the merge, but it doesn't fit the version before: {step[0]}. "
            f"{why[step[0]]}."
        )
    return old, separate, notes


def changed_since(
    record: dict[str, Any], after: dict[str, Any], now: dict[str, Any], unmoved: str | None
) -> Iterator[tuple[str, Any]]:
    """The settings that differ from what they were right after the update, when the older t3rig's
    own file still counted or had just been moved. While it's still there, as after a new version
    that failed as it started, its settings count and not the ones in tasks.yaml. The page saves
    nothing before it's moved, so they're as they were."""
    then = values(after)
    with suppress(TaskError, ValueError):
        project = parse_project(record["result"], Path(record["path"]), lambda path: True)
        changes = json.loads(record["settings"] or "{}")
        then |= settings(with_changes(project, changes)[0])
        if unmoved is not None:
            names = counting(project)
            now = {x: now[x] for x in now.keys() - {names.get(y, y) for y in changes}}
    for name, value in now.items():
        if name in then and value != then[name]:
            yield name, value


def with_separate(
    old: str,
    separate: str | None,
    new: dict[str, Any],
    path: Path,
    there: Callable[[Path], bool],
) -> str:
    """The older t3rig's file of settings with these too."""
    project = parse_project(old, path, there)
    known, before = everyday(project), counting(project)
    try:
        changes = json.loads(separate or "{}")
    except ValueError:
        changes = {}
    for name, value in new.items():
        if name not in known:
            raise TaskError(f"tasks.yaml has no {name} there")
        changes.pop(name, None)
        if old_name(name) in before:
            changes.pop(old_name(name), None)
        if value != known[name]:
            changes[name] = value
    if problems := with_changes(project, changes)[1]:
        for where in {part(name) for name in new} & problems.keys():
            raise TaskError(problems[where])
    return json.dumps(changes, indent=2)
