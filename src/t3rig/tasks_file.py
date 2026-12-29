"""The text of tasks.yaml: its everyday settings are changed in place, and all else stays byte for
byte. Also the file itself, how it's written safely, and what git has of it."""

import fcntl
import os
import re
import subprocess
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import yaml

from t3rig.project import OLD_KEYS, reviews_of
from t3rig.threads import TaskError
from t3rig.worktrees import _git

# Where a setting that's missing goes: behind the first of these that its mapping has.
BEHIND = {"model": ("provider",), "effort": ("model", "provider"), "reviews": ("steps",)}


# Reading it.


def read(path: Path) -> str:
    try:
        return path.read_bytes().decode()  # As it is, with its own line ends.
    except (OSError, UnicodeError) as error:
        raise TaskError(f"{path.name} can't be read: {error}") from error


def data(text: str) -> dict[str, Any]:
    try:
        found = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError, ValueError) as error:
        raise TaskError(f"tasks.yaml can't be read: {error}") from error
    if not isinstance(found, dict):
        raise TaskError("tasks.yaml can't be read: it isn't a mapping")
    return found


def values(raw: dict[str, Any]) -> dict[str, Any]:
    """Every setting that the page can change, by its name, as loading the file gives it. Without
    the rules, since a file can be from another version of t3rig. None if it's left out."""

    def text(value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    try:
        found = {
            "max_parallel": raw.get("max_parallel", 1),
            "wake_lead_minutes": raw.get("wake_lead_minutes"),
        }
        for name, task in raw["tasks"].items():
            found[f"tasks.{name}.model"] = text(task.get("model"))
            found[f"tasks.{name}.effort"] = text(task.get("effort"))
        for name, flow in raw.get("workflows", {}).items():
            checks = [s for s in flow["steps"] if raw["tasks"][s].get("returns_to")]
            if checks:
                found[f"workflows.{name}.reviews"] = reviews_of(flow, checks)
        return found
    except (AttributeError, KeyError, TypeError) as error:
        raise TaskError("tasks.yaml can't be read: its tasks or workflows are damaged") from error


def place(name: str) -> tuple[str, ...]:
    """Where a setting is in the file. A task's name can have dots."""
    where, _, key = name.rpartition(".")
    kind, _, item = where.partition(".")
    return (kind, item, key) if where else (key,)


def written(raw: dict[str, Any], name: str) -> Any:
    """What `edit` needs to give a setting the value it has here: None if its line is missing."""
    *where, key = place(name)
    found = raw
    for step in where:
        found = found[step]
    if key == "reviews" and any(old in found for old in OLD_KEYS):
        return values(raw)[name]
    return found.get(key)


def by_hand(one: dict[str, Any], other: dict[str, Any]) -> list[str]:
    """What differs between two files apart from the settings that the page can change."""
    settings = {place(name) for raw in (one, other) for name in values(raw)}
    settings |= {(*x[:-1], old) for x in settings if x[-1] == "reviews" for old in OLD_KEYS}
    flat = [flatten(raw) for raw in (one, other)]
    names = [x for x in flat[0] | flat[1] if x not in settings]
    return [".".join(map(str, x)) for x in names if flat[0].get(x, flat) != flat[1].get(x, flat)]


def flatten(value: Any, where: tuple = ()) -> dict[tuple, Any]:
    if not isinstance(value, dict) or not value:
        return {where: value}
    return {k: v for key, x in value.items() for k, v in flatten(x, (*where, key)).items()}


# Changing it.


def edit(text: str, changes: Mapping[str, Any]) -> str:
    """The text with these settings, by name. None takes a setting's line out, and leaves a comment
    that was behind it. The result is loaded and compared, so nothing else can have changed."""
    before = new = text
    expected = unshared(data(text))
    for name in sorted(changes, key=lambda name: (part(name), name.endswith(".effort"))):
        *where, key = place(name)
        value, older = changes[name], OLD_KEYS if key == "reviews" else ()
        inside = expected
        for step in where:
            inside = inside.get(step) if isinstance(inside, dict) else None
        if not isinstance(inside, dict):
            raise TaskError(f"{name} isn't in tasks.yaml any more")
        for old in (key, *older):
            inside.pop(old, None)
        if value is not None:
            inside[key] = value
        try:
            new = with_key(new, where, key, value, older)
        except (Unclear, yaml.YAMLError):
            new = before
            break
    try:
        same = unshared(data(new)) == expected
    except TaskError:
        same = False
    if not same:
        raise TaskError(
            f"{', '.join(changes)} can't be changed here because of how it's written in "
            f"tasks.yaml, such as a value that's shared. Change it there by hand"
        )
    return new


class Unclear(Exception):
    """The place of a value can't be told from the text."""


def part(name: str) -> str:
    """What a setting is checked with: a step's model and effort belong together."""
    return name.rpartition(".")[0] or name


def unshared(value: Any) -> Any:
    """A copy in which nothing is in two places, as an anchor in YAML makes it."""
    if isinstance(value, dict):
        return {key: unshared(x) for key, x in value.items()}
    return [unshared(x) for x in value] if isinstance(value, list) else value


def with_key(text: str, where: list[str], key: str, value: Any, older: tuple[str, ...]) -> str:
    """The text with one key of the mapping at `where` set, or taken out for None. The `older` keys
    go: the first one's line is used if there's none for `key`."""
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    for step in where:
        node = next((v for k, v in reversed(node.value) if k.value == step), None)
        if not isinstance(node, yaml.MappingNode):
            raise Unclear
    same = [pair for pair in node.value if pair[0].value in (key, *older)]
    if value is None or len(same) > 1:
        if not same:
            return text
        return with_key(without(text, node, same[-1]), where, key, value, older)
    if same:
        old_key, old = same[0]
        begin, end = old_key.start_mark.index, end_of(old_key, old)
        if old_key.value == key:
            begin = old.start_mark.index
            style = old.style if isinstance(old, yaml.ScalarNode) else None
            return text[:begin] + render(value, style) + text[end:]
        return f"{text[:begin]}{key}: {render(value)}{text[end:]}"
    return with_new(text, node, key, f"{key}: {render(value)}")


def render(value: Any, style: str | None = None) -> str:
    """A value as YAML on one line, also right inside `{…}`. A text keeps the quotes it had."""
    if not isinstance(value, str):
        return str(value)
    style = '"' if "\n" in value else style
    options = {"width": float("inf"), "allow_unicode": True, "default_style": style}
    return yaml.safe_dump([value], default_flow_style=True, **options).strip()[1:-1]


def end_of(key: yaml.Node, value: yaml.Node) -> int:
    """Where the value of this key ends in the text."""
    if value.start_mark.index < key.end_mark.index:
        raise Unclear  # An alias: its value is elsewhere.
    if isinstance(value, yaml.ScalarNode):
        if value.style in ("|", ">"):
            raise Unclear
        return value.end_mark.index
    if value.flow_style:
        return value.end_mark.index
    last = value.value[-1]
    return end_of(key, last[1] if isinstance(last, tuple) else last)


def without(text: str, node: yaml.MappingNode, pair: tuple[yaml.Node, yaml.Node]) -> str:
    begin, end = pair[0].start_mark.index, end_of(*pair)
    if node.flow_style:
        if comma := re.compile(r"(?:\s|#[^\n]*)*,").match(text, end):
            if text[end : comma.end()].strip() != ",":  # With a comment before it, which stays.
                return text[:begin] + text[end : comma.end() - 1] + text[comma.end() :]
            end = comma.end()
            return text[:begin] + text[end:].lstrip(" ")
        before = text[:begin].rstrip(" \t")
        return (before[:-1] if before.endswith(",") else text[:begin]) + text[end:]
    line = text.rfind("\n", 0, begin) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end
    comment = text[end:line_end].strip()
    if text[line:begin].strip() or (comment and not comment.startswith("#")):
        raise Unclear
    if comment:
        return text[:begin] + text[end:].lstrip(" \t")
    return text[:line] + text[line_end + 1 :]


def with_new(text: str, node: yaml.MappingNode, key: str, new: str) -> str:
    """The text with a new line, or inside `{…}` a new entry. It goes behind the one it belongs to,
    or at the top level behind the last one that's a single value."""
    pairs = {k.value: (k, v) for k, v in node.value}
    if key in BEHIND:
        found = [pairs[x] for x in BEHIND[key] if x in pairs]
    else:
        found = [p for p in reversed(pairs.values()) if isinstance(p[1], yaml.ScalarNode)]
    for before in found:
        try:
            end = end_of(*before)
        except Unclear:
            continue
        if node.flow_style:
            return f"{text[:end]}, {new}{text[end:]}"
        indent = " " * before[0].start_mark.column
        line_end = text.find("\n", end)
        if line_end < 0:
            return f"{text}\n{indent}{new}"
        ending = "\r\n" if text[line_end - 1] == "\r" else "\n"
        return f"{text[: line_end + 1]}{indent}{new}{ending}{text[line_end + 1 :]}"
    if not node.value:
        raise Unclear
    first = node.value[0][0].start_mark
    if node.flow_style:
        return f"{text[: first.index]}{new}, {text[first.index :]}"
    ending = "\r\n" if "\r\n" in text else "\n"
    return f"{text[: first.index]}{new}{ending}{' ' * first.column}{text[first.index :]}"


# Writing it.


@contextmanager
def locked(state: Path) -> Iterator[None]:
    """Hold this while reading a tasks.yaml to change it, or the main folder: one at a time, also
    among processes. Never for as long as a command of the project runs."""
    state.parent.mkdir(parents=True, exist_ok=True)
    with open(state.with_suffix(".tasks.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def beside(path: Path) -> Path:
    """Where the new content is until it's complete. A crash can leave it, and the next one uses
    the same name."""
    return path.with_name(f".{path.name}.t3rig")


def write(path: Path, content: bytes, mode: int = 0o600) -> None:
    """Replace a file in one step, so that a crash or a power cut leaves the old one or the new
    one. A symbolic link stays one."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    new = beside(path)
    new.unlink(missing_ok=True)
    try:
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(new, path)
    except BaseException:
        new.unlink(missing_ok=True)
        raise
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def replace(path: Path, text: str) -> None:
    """Write a tasks.yaml, with its permissions."""
    try:
        if not os.access(path, os.W_OK):
            raise PermissionError("it's read-only")
        write(path, text.encode(), path.stat().st_mode & 0o7777)
    except (OSError, UnicodeError) as error:
        why = getattr(error, "strerror", None) or error
        raise TaskError(f"tasks.yaml can't be written: {why}") from error


# What git has of it.


def in_git(path: Path, main: Path) -> tuple[Path, str] | None:
    """The top folder of the main folder's repository and the file's path in it. None if the last
    commit there doesn't have the file."""
    path, top = path.resolve(), _git(main, "rev-parse", "--show-toplevel")
    if not top or _git(path.parent, "rev-parse", "--show-toplevel") != top:
        return None
    name = path.relative_to(Path(top).resolve()).as_posix()
    return (Path(top), name) if blob(Path(top), "HEAD", name) is not None else None


def blob(top: Path, commit: str, name: str) -> str | None:
    """A file as git would write it into the folder, at a commit. None if that has no such file."""
    result = subprocess.run(
        ["git", "-C", str(top), "cat-file", "--filters", f"{commit}:{name}"], capture_output=True
    )
    try:
        return result.stdout.decode() if result.returncode == 0 else None
    except UnicodeError:
        return None


def committed(path: Path, main: Path) -> dict[str, Any] | None:
    """What the last commit has as tasks.yaml, or None."""
    found = in_git(path, main)
    try:
        return data(blob(found[0], "HEAD", found[1]) or "") if found else None
    except TaskError:
        return None
