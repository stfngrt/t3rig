"""The text of tasks.yaml: its settings, roles and workflows are changed in place, and all else
stays byte for byte. Also the file itself, how it's written safely, and what git has of it."""

import fcntl
import os
import re
import subprocess
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import yaml

from t3rig.project import FLAGS, FLOW_FIELDS, LOWEST, OLD_KEYS, ROLE_FIELDS, reviews_of
from t3rig.threads import TaskError
from t3rig.worktrees import _git

# Where a setting that's missing goes: behind the first of these that its mapping has.
BEHIND = {
    "model": ("provider",),
    "effort": ("model", "provider"),
    "mode": ("effort", "model", "provider"),
    **dict.fromkeys((*FLAGS, "returns_to"), ("mode", "effort", "model", "provider")),
    "reviews": ("steps",),
    "then": ("reviews", "steps"),
}
WIDE = 80  # A role's instructions that are longer than this get lines of their own.
Entry = tuple[str, str]  # A whole role or workflow: "tasks" or "workflows", and its name.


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
    the rules, since a file can be from another version of t3rig. None if it's left out. Also the
    `reviews` of a workflow without checks, which count again once it has one."""

    def text(value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    try:
        found = {
            "max_parallel": raw.get("max_parallel", 1),
            "wake_lead_minutes": raw.get("wake_lead_minutes"),
            "default_workflow": text(raw.get("default_workflow")),
        }
        defaults = {"mode": LOWEST, **FLAGS}
        for name, task in raw["tasks"].items():
            for key in ROLE_FIELDS:
                found[f"tasks.{name}.{key}"] = text(task.get(key, defaults.get(key)))
        for name, flow in raw.get("workflows", {}).items():
            found[f"workflows.{name}.steps"] = list(flow["steps"])
            found[f"workflows.{name}.then"] = text(flow.get("then"))
            found[f"workflows.{name}.reviews"] = reviews_of(flow, checks_of(raw, name))
        return found
    except (AttributeError, KeyError, TypeError) as error:
        raise TaskError("tasks.yaml can't be read: its tasks or workflows are damaged") from error


def checks_of(raw: dict[str, Any], flow: str) -> list[str]:
    """The steps of a workflow that are checks."""
    steps = raw["workflows"][flow]["steps"]
    return [step for step in steps if raw["tasks"][step].get("returns_to")]


def entries(raw: dict[str, Any]) -> dict[Entry, Any]:
    """Every role and workflow in the file."""
    return {
        (kind, name): entry
        for kind in ("tasks", "workflows")
        for name, entry in (raw.get(kind) or {}).items()
    }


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
        return values(raw).get(name)
    return found.get(key)


def by_hand(one: dict[str, Any], other: dict[str, Any]) -> list[str]:
    """What differs between two files apart from what the page can change: its settings, and which
    roles and workflows there are."""
    both = entries(one).keys() & entries(other).keys()
    settings = {
        (kind, x, key) for kind, x in both for key in (*ROLE_FIELDS, *FLOW_FIELDS, *OLD_KEYS)
    }
    settings |= {("max_parallel",), ("wake_lead_minutes",), ("default_workflow",)}
    flat = [flatten(raw) for raw in (one, other)]
    names = [
        x
        for x in flat[0] | flat[1]
        if x not in settings and (x[0] not in ("tasks", "workflows") or x[:2] in both)
    ]
    return [".".join(map(str, x)) for x in names if flat[0].get(x, flat) != flat[1].get(x, flat)]


def flatten(value: Any, where: tuple = ()) -> dict[tuple, Any]:
    if not isinstance(value, dict) or not value:
        return {where: value}
    return {k: v for key, x in value.items() for k, v in flatten(x, (*where, key)).items()}


# Changing it.


def edit(
    text: str,
    changes: Mapping[str, Any],
    add: Mapping[Entry, dict[str, Any]] | None = None,
    remove: Iterable[Entry] = (),
    like: str = "",
) -> str:
    """The text with these settings, by name, and with whole roles and workflows added and removed.
    None takes a setting's line out, and leaves a comment that was behind it. What's the same in
    `like`, another version of the file, is written as it is there. The result is loaded and
    compared, so nothing else can have changed."""
    add, remove = add or {}, list(remove)
    names = sorted(changes, key=lambda name: (part(name), name.endswith(".effort")))
    expected = comparable(data(text))
    for (kind, name), value in add.items():
        expected[kind] = {**(expected.get(kind) or {}), name: value}
    for kind, name in remove:
        if name not in (expected.get(kind) or {}):
            raise TaskError(f"{name} isn't in tasks.yaml any more")
        del expected[kind][name]
        if not expected[kind]:
            del expected[kind]
    for name in names:
        *where, key = place(name)
        inside = expected
        for step in where:
            inside = inside.get(step) if isinstance(inside, dict) else None
        if not isinstance(inside, dict):
            raise TaskError(f"{name} isn't in tasks.yaml any more")
        for old in (key, *(OLD_KEYS if key == "reviews" else ())):
            inside.pop(old, None)
        if changes[name] is not None:
            inside[key] = changes[name]
    expected = comparable(expected)
    for source in dict.fromkeys((like, "")):
        with suppress(Unclear, yaml.YAMLError, TaskError):
            new = text
            for (kind, name), value in add.items():
                new = with_entry(new, kind, name, value, source)
            for kind, name in remove:
                new = without_entry(new, kind, name)
            for name in names:
                *where, key = place(name)
                older = OLD_KEYS if key == "reviews" else ()
                new = with_key(new, where, key, changes[name], older, source)
            if comparable(data(new)) == expected:
                return new
    what = [*names, *(name for _, name in (*add, *remove))]
    raise TaskError(
        f"{', '.join(what)} can't be changed here because of how it's written in "
        f"tasks.yaml, such as a value that's shared. Change it there by hand"
    )


class Unclear(Exception):
    """The place of a value can't be told from the text."""


def part(name: str) -> str:
    """What a setting is checked with: a step's model and effort belong together."""
    return name.rpartition(".")[0] or name


def comparable(raw: dict[str, Any]) -> dict[str, Any]:
    """What a file says, as `unshared`. Line ends around a role's instructions say nothing."""
    raw = unshared(raw)
    for task in (raw.get("tasks") or {}).values():
        if isinstance(task, dict) and isinstance(task.get("instructions"), str):
            task["instructions"] = task["instructions"].strip()
    return raw


def unshared(value: Any) -> Any:
    """A copy in which nothing is in two places, as an anchor in YAML makes it."""
    if isinstance(value, dict):
        return {key: unshared(x) for key, x in value.items()}
    return [unshared(x) for x in value] if isinstance(value, list | tuple) else value


def find(text: str, where: Iterable[str]) -> yaml.MappingNode:
    """The mapping at this place."""
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    for step in where:
        node = next((v for k, v in reversed(node.value) if k.value == step), None)
        if not isinstance(node, yaml.MappingNode):
            raise Unclear
    return node


def with_key(
    text: str, where: list[str], key: str, value: Any, older: tuple[str, ...], like: str = ""
) -> str:
    """The text with one key of the mapping at `where` set, or taken out for None. The `older` keys
    go: the first one's line is used if there's none for `key`."""
    node = find(text, where)
    same = [pair for pair in node.value if pair[0].value in (key, *older)]
    if value is None or len(same) > 1:
        if not same:
            return text
        return with_key(without(text, node, same[-1]), where, key, value, older, like)
    source = Source(like, where, key, value)
    if same:
        old_key, old = same[0]
        begin, end = old_key.start_mark.index, end_of(text, old_key, old)
        column = None if node.flow_style else old_key.start_mark.column
        if old_key.value != key:
            return f"{text[:begin]}{key}: {render(value)}{text[end:]}"
        if isinstance(old, yaml.SequenceNode) and not old.flow_style and not source.pair:
            return with_items(text, old, value)
        if (
            isinstance(old, yaml.SequenceNode)
            and not source.pair
            and "#" in "".join(between(text, old))
        ):
            return with_commented(text, old, value)
        begin = old.start_mark.index
        new = source.value(column)
        if new is None:
            new = in_lines(value, column, ending(text)) if key == "instructions" else None
        if new is None:
            new = render(value, old.style if isinstance(old, yaml.ScalarNode) else None)
        return text[:begin] + new + text[end:]
    if key in BEHIND:
        prior = [*source.prior, *BEHIND[key]]
    else:  # Behind the last one that's a single value.
        single = [k.value for k, v in reversed(node.value) if isinstance(v, yaml.ScalarNode)]
        prior = [*source.prior, *single]
    return with_pair(text, node, key, value, prior, source)


class Source:
    """How another version of the file writes this key, if its value there is the same: `pair`."""

    def __init__(self, text: str, where: Iterable[str], key: str, value: Any):
        self.text, self.pair, self.prior = text, None, []
        with suppress(Unclear, yaml.YAMLError):
            node = find(text, where) if text else None
            names = [k.value for k, _ in node.value] if node else []
            if names.count(key) != 1:
                return
            at = names.index(key)
            self.prior = names[:at][::-1]  # What comes before it, the nearest first.
            raw = data(text)
            for step in where:
                raw = raw[step]
            if isinstance(node.value[at][1], yaml.ScalarNode) and node.value[at][1].style in (
                "|",
                ">",
            ):
                same = raw[key].strip() == str(value).strip()
            else:
                same = raw[key] == value
            if same:
                self.end = end_of(text, *node.value[at])
                self.pair, self.node = node.value[at], node

    def value(self, column: int | None) -> str | None:
        """The value as it's written there, if that fits where its key is in this column, or for
        None inside `{…}`."""
        if not self.pair or bool(self.node.flow_style) != (column is None):
            return None
        found = self.text[self.pair[1].start_mark.index : self.end]
        same = "\n" not in found or self.pair[0].start_mark.column == column
        return found if same else None

    def lines(self, column: int) -> tuple[str, str, str] | None:
        """The key with its value and what's behind it on the line, what was between that and the
        key before it, and the empty lines that followed."""
        if not self.pair or self.node.flow_style or self.pair[0].start_mark.column != column:
            return None
        begin = self.pair[0].start_mark.index - column
        line_end = end_of_line(self.text, self.end)
        at, gap = [k.value for k, _ in self.node.value].index(self.pair[0].value), ""
        if at:
            gap = self.text[
                end_of_line(self.text, end_of(self.text, *self.node.value[at - 1])) : begin
            ]
        after = re.compile(r"(?:[ \t]*\r?\n)*").match(self.text, line_end).group()
        return self.text[begin:line_end], gap, after


def with_entry(text: str, kind: str, name: str, value: dict[str, Any], like: str) -> str:
    """The text with a new role or workflow, behind the last one or where `like` has it."""
    if not find(text, []).value or all(k.value != kind for k, _ in find(text, []).value):
        source = Source(like, [], kind, {name: value})
        return with_pair(
            text, find(text, []), kind, {name: value}, [*source.prior, "tasks"], source
        )
    node, source = find(text, [kind]), Source(like, [kind], name, value)
    names = [k.value for k, _ in node.value]
    if name in names:
        raise Unclear
    prior = source.prior if source.pair else names[::-1]
    return with_pair(text, node, name, value, prior, source)


def without_entry(text: str, kind: str, name: str) -> str:
    """The text without this role or workflow. With the last one, `kind` goes too."""
    node = find(text, [kind])
    pair = next(pair for pair in reversed(node.value) if pair[0].value == name)
    if len(node.value) == 1:
        node = find(text, [])
        pair = next(pair for pair in reversed(node.value) if pair[0].value == kind)
    if node.flow_style:
        return without(text, node, pair)
    begin = text.rfind("\n", 0, pair[0].start_mark.index) + 1
    end = end_of_line(text, end_of(text, *pair))
    if text[begin : pair[0].start_mark.index].strip():
        raise Unclear
    before = re.search(r"\n([ \t]*\r?\n)$", text[:begin])
    if before and re.compile(r"[ \t]*\r?(\n|$)").match(text, end):
        begin -= len(before.group(1))  # Not two empty lines in a row.
    return text[:begin] + text[end:]


def with_items(text: str, node: yaml.SequenceNode, value: list[str]) -> str:
    """The text with these steps in a list that has a line for each. One that was there keeps its
    line, with a comment in or above it."""
    begin = text.rfind("\n", 0, node.start_mark.index) + 1
    indent, at, lines = " " * node.start_mark.column, begin, []
    for item in node.value:
        end = end_of_line(text, end_of(text, item, item))
        lines.append((item.value, text[at:end]))
        at = end
    new = ""
    for step in value:
        found = next((line for line in lines if line[0] == step), None)
        if found:
            lines.remove(found)
        line = found[1] if found else f"{indent}- {render(step)}{ending(text)}"
        new += line if line.endswith("\n") else line + ending(text)
    return text[:begin] + new + text[at:]


def between(text: str, node: yaml.SequenceNode) -> list[str]:
    """What's before, between and behind the items of a list in brackets."""
    marks = [node.start_mark.index + 1]
    for item in node.value:
        marks += [item.start_mark.index, item.end_mark.index]
    marks.append(node.end_mark.index - 1)
    return [text[a:b] for a, b in zip(marks[::2], marks[1::2], strict=True)]


def with_commented(text: str, node: yaml.SequenceNode, value: list[str]) -> str:
    """The text with these steps in a list in brackets that has comments. Each step gets a line, and
    one that was there keeps the comments above it and behind it."""
    begin = text.rfind("\n", 0, node.start_mark.index) + 1
    indent = " " * (len(text[begin:]) - len(text[begin:].lstrip(" ")) + 2)
    behind, above = [], []  # Around the item before each gap, and the one after it.
    for gap in between(text, node):
        first, *rest = [re.search("#.*", line) for line in gap.splitlines() or [""]]
        behind.append(f" {first[0].rstrip()}" if first else "")
        above.append([f"{indent}{x[0].rstrip()}" for x in rest if x])
    items = [
        (item.value, [*above[i], indent + text_of(text, item) + "," + behind[i + 1]])
        for i, item in enumerate(node.value)
    ]
    lines = ["[" + behind[0]]
    for step in value:
        found = next((item for item in items if item[0] == step), None)
        if found:
            items.remove(found)
        lines += found[1] if found else [f"{indent}{render(step)},"]
    last = gap.splitlines()[-1] if "\n" in gap and not gap.endswith("\n") else indent
    lines += [*above[-1], (last if last.isspace() else indent) + "]"]
    return text[: node.start_mark.index] + ending(text).join(lines) + text[node.end_mark.index :]


def text_of(text: str, node: yaml.Node) -> str:
    return text[node.start_mark.index : node.end_mark.index]


def ending(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def end_of_line(text: str, at: int) -> int:
    """Where the next line begins."""
    return text.find("\n", at) + 1 or len(text)


def render(value: Any, style: str | None = None) -> str:
    """A value as YAML on one line, also right inside `{…}`. A text keeps the quotes it had."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{render(k)}: {render(v)}" for k, v in value.items()) + "}"
    if isinstance(value, str):
        style = '"' if "\n" in value else style if style in ("'", '"') else None
    else:
        style = None
    options = {"width": float("inf"), "allow_unicode": True, "default_style": style}
    value = list(value) if isinstance(value, tuple) else value
    return yaml.safe_dump([value], default_flow_style=True, **options).strip()[1:-1]


def in_lines(value: str, column: int | None, end: str) -> str | None:
    """A long text as a block of lines, for a key in this column. None if it's short, inside `{…}`,
    or has something that a block can't hold."""
    if column is None or ("\n" not in value and len(value) <= WIDE):
        return None
    indent = " " * (column + 2)
    lines = [f"{indent}{line}" if line else "" for line in value.strip().split("\n")]
    block = end.join(["|", *lines])
    try:
        same = yaml.safe_load(f"{' ' * column}a: {block}{end}")["a"].strip() == value.strip()
    except yaml.YAMLError:
        same = False
    return block if same else None


def in_block(key: str, value: Any, column: int, end: str) -> str:
    """A key with its value, on lines of its own from this column on, without the last line end."""
    start = " " * column + render(key) + ":"
    if isinstance(value, dict):
        return end.join([start, *(in_block(k, v, column + 2, end) for k, v in value.items())])
    text = in_lines(value, column, end) if key == "instructions" else None
    return f"{start} {render(value) if text is None else text}"


def end_of(text: str, key: yaml.Node, value: yaml.Node) -> int:
    """Where the value of this key ends in the text."""
    if value is not key and value.start_mark.index < key.end_mark.index:
        raise Unclear  # An alias: its value is elsewhere.
    if isinstance(value, yaml.ScalarNode):
        if value.style in ("|", ">"):  # Its last line, without the empty ones behind it.
            begin = value.start_mark.index
            last = begin + len(text[begin : value.end_mark.index].rstrip())
            line_end = text.find("\n", last)
            line_end = len(text) if line_end < 0 else line_end
            return line_end - (text[line_end - 1] == "\r")
        return value.end_mark.index
    if value.flow_style:
        return value.end_mark.index
    last = value.value[-1]
    return end_of(text, *(last if isinstance(last, tuple) else (key, last)))


def without(text: str, node: yaml.MappingNode, pair: tuple[yaml.Node, yaml.Node]) -> str:
    begin, end = pair[0].start_mark.index, end_of(text, *pair)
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


def with_pair(
    text: str, node: yaml.MappingNode, key: str, value: Any, prior: list[str], source: Source
) -> str:
    """The text with a new key in this mapping, behind the first of `prior` that it has."""
    pairs, column = {k.value: (k, v) for k, v in node.value}, None
    if not node.value:
        raise Unclear
    if not node.flow_style:
        column = node.value[0][0].start_mark.column
    short = f"{render(key)}: {source.value(column) or render(value)}"
    for before in (pairs[x] for x in prior if x in pairs):
        try:
            end = end_of(text, *before)
        except Unclear:
            continue
        if column is None:
            return f"{text[:end]}, {short}{text[end:]}"
        at = end_of_line(text, end)
        new, gap, after = source.lines(column) or (
            in_block(key, value, column, ending(text)),
            "",
            "",
        )
        if not source.pair and isinstance(value, dict) and spaced(text, node):
            gap = ending(text)
        still = text[at:].startswith(gap)
        if gap.strip() or (gap and still and source.pair and not after):
            # What was above it is still there, or was taken out by hand.
            at, gap = at + len(gap) * still, ""
        if not text[:at].endswith("\n"):
            return f"{text[:at]}{ending(text)}{gap}{new.rstrip()}"
        return text[:at] + gap + new + ("" if new.endswith("\n") else ending(text)) + text[at:]
    first = node.value[0][0].start_mark
    if column is None:
        return f"{text[: first.index]}{short}, {text[first.index :]}"
    found = source.lines(column)
    new = (
        found[0].rstrip("\r\n") if found else in_block(key, value, column, ending(text))
    ).lstrip()
    return f"{text[: first.index]}{new}{ending(text)}{' ' * column}{text[first.index :]}"


def spaced(text: str, node: yaml.MappingNode) -> bool:
    """Whether an empty line is above the last of several entries."""
    begin = node.value[-1][0].start_mark.index
    return len(node.value) > 1 and bool(re.search(r"\n[ \t]*\r?\n[ \t]*$", text[:begin]))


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
    one. A symbolic link stays one. An error means that it's the old one."""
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
    with suppress(OSError):  # It's the new one already. This only makes a power cut keep that.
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


def committed_text(path: Path, main: Path) -> str | None:
    """The last commit's tasks.yaml, or None."""
    found = in_git(path, main)
    return blob(found[0], "HEAD", found[1]) if found else None


def committed(path: Path, main: Path) -> dict[str, Any] | None:
    """What the last commit has as tasks.yaml, or None."""
    try:
        return data(committed_text(path, main) or "")
    except TaskError:
        return None
