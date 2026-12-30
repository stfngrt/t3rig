"""Changing settings in the text of a tasks.yaml: only the lines concerned differ."""

import os
import stat
import threading
from difflib import unified_diff
from pathlib import Path

import pytest
import yaml
from test_merge_requests import TASKS

from t3rig import tasks_file
from t3rig.project import load_project, parse_project
from t3rig.settings import settings
from t3rig.tasks_file import edit, values
from t3rig.threads import TaskError

OWN, EXAMPLE = Path("tasks.yaml"), Path("examples/tasks.yaml")
TEXTS = {
    "own": OWN.read_text(),
    "example": EXAMPLE.read_text(),
    "flow": TASKS,
}


def differing(before, after):
    """The lines that went and came."""
    lines = list(unified_diff(before.splitlines(True), after.splitlines(True), n=0))[2:]
    return [x[1:] for x in lines if x[0] == "-"], [x[1:] for x in lines if x[0] == "+"]


def load(text, path=OWN):
    return settings(parse_project(text, path.absolute()))


@pytest.mark.parametrize("which", TEXTS)
def test_the_values_are_those_that_loading_gives(which):
    path = EXAMPLE if which == "example" else OWN
    flows = parse_project(TEXTS[which], path.absolute()).workflows
    reviews = {f"workflows.{name}.reviews": flow.reviews for name, flow in flows.items()}
    assert values(yaml.safe_load(TEXTS[which])) == load(TEXTS[which], path) | reviews


@pytest.mark.parametrize("which", TEXTS)
def test_every_setting_is_changed_added_and_emptied(which):
    """Each by itself: loading gives the new value and the old others, and the rest stays."""
    text = TEXTS[which]
    known = load(text)
    for name, old in known.items():
        key = name.rpartition(".")[2]
        if key not in ("max_parallel", "wake_lead_minutes", "model", "effort", "reviews"):
            continue
        new = {"model": "claude-x", "effort": "low"}.get(key, 7)
        needed = {}
        if key == "effort" and known[name[:-6] + "model"] is None:
            needed = {name[:-6] + "model": "gpt-6"}
        changed = edit(text, needed | {name: new})
        assert load(changed) == known | needed | {name: new}, name
        gone, came = differing(text, changed)
        assert len(gone) <= 1 and len(came) <= 1 + len(needed), name
        for line in gone:  # A comment behind the value stays.
            assert "#" not in line or line.partition("#")[2] in came[0]
        assert edit(changed, dict.fromkeys(needed) | {name: old}) == text or old is not None
        if old is not None and key not in ("max_parallel", "reviews"):
            assert edit(changed, {name: old}) == text, name

        if key in ("max_parallel", "reviews"):
            continue
        emptied = {name: None} | ({name[:-5] + "effort": None} if key == "model" else {})
        without = edit(changed, emptied)
        assert load(without) == known | needed | emptied, name
        assert [c for c in text.splitlines() if c.strip().startswith("#")] == [
            c
            for c in without.splitlines()
            if c.strip().startswith("#") and c.strip() in map(str.strip, text.splitlines())
        ]
        assert text.count("#") == without.count("#")


LONG = "\n".join(  # 200 lines, with all that means something in YAML.
    [
        "# Not a comment: a 'heading'",
        'key: "value" \\n',
        "",
        "  - 🤖 {a}: [b] & *c",
        "\tTab ",
        "%x @y",
    ]
    * 34
)[:-1]


@pytest.mark.parametrize("which", TEXTS)
def test_every_other_field_is_changed_and_goes_back(which):
    """The lines that differ are only the setting's own, and going back gives the same file."""
    text, name = TEXTS[which], "implement"
    raw, known = yaml.safe_load(text), load(text)
    flow = next(iter(raw["workflows"]))
    values = {
        "provider": "codex" if known["tasks.implement.provider"] != "codex" else "claude-code",
        "mode": "full-access",
        "instructions": LONG,
        "talks": not known["tasks.implement.talks"],
        "comments": False,
        "waits": True,
    }
    changes = {f"tasks.{name}.{key}": value for key, value in values.items()}
    changes[f"workflows.{flow}.steps"] = [name, *known[f"workflows.{flow}.steps"], name]
    for setting, new in changes.items():
        changed = edit(text, {setting: new})
        assert load(changed)[setting] == new
        assert {k: v for k, v in load(changed).items() if k != setting} == {
            k: v for k, v in known.items() if k != setting
        }
        gone, came = differing(text, changed)
        assert setting.endswith("instructions") or (len(gone) <= 1 and len(came) == 1), setting
        assert edit(changed, {setting: tasks_file.written(raw, setting)}, like=text) == text


@pytest.mark.parametrize("which", TEXTS)
def test_every_role_and_workflow_is_removed_and_brought_back(which):
    text = TEXTS[which]
    found = tasks_file.entries(yaml.safe_load(text))
    for entry, value in found.items():
        without = edit(text, {}, remove=[entry])
        left = {x: y for x, y in found.items() if x != entry}
        assert tasks_file.entries(yaml.safe_load(without)) == left
        assert not differing(text, without)[1]
        assert edit(without, {}, {entry: value}, like=text) == text, entry


@pytest.mark.parametrize(("which", "ends"), [("own", "\n"), ("example", "\r\n"), ("flow", "\n")])
def test_a_new_role_and_workflow_leave_every_other_line(which, ends):
    text = TEXTS[which].replace("\n", ends)
    role = {"provider": "codex", "talks": True, "instructions": LONG}
    names = ["careful-ui", "a.model", "on", "123"]
    add = {("tasks", name): role for name in names}
    add |= {("workflows", name): {"steps": [name, "implement"], "reviews": 1} for name in names}
    changed = edit(text, {}, add)
    assert not differing(text, changed)[0]
    assert ("\n" in changed.replace("\r\n", "")) == (ends == "\n")
    project = parse_project(changed, OWN.absolute())
    for name in names:
        assert project.tasks[name].instructions == LONG.strip()
        assert project.workflows[name].steps == (name, "implement")
    assert edit(changed, {}, remove=add) == text


def test_what_a_new_role_looks_like():
    role = {"provider": "codex", "instructions": "First: read.\n\n# Then"}
    flow = {"steps": ["ui", "review"], "reviews": 1}
    changed = edit(TASKS, {}, {("tasks", "ui"): role, ("workflows", "on"): flow})
    assert differing(TASKS, changed)[1] == [
        "  ui:\n",
        "    provider: codex\n",
        "    instructions: |\n",
        "      First: read.\n",
        "\n",
        "      # Then\n",
        "  'on':\n",
        "    steps: [ui, review]\n",
        "    reviews: 1\n",
    ]


def test_the_last_workflow_takes_its_heading_with_it():
    start = "tasks:\n  a: {provider: codex, instructions: A.}\n"
    text = start + "\nworkflows:  # All.\n  b: {steps: [a]}\n"
    entry = {("workflows", "b"): {"steps": ["a"]}}
    without = edit(text, {}, remove=entry)
    assert without == start and edit(without, {}, entry, like=text) == text
    assert yaml.safe_load(edit(without, {}, entry)) == yaml.safe_load(text)


def test_a_list_of_steps_with_a_line_each_keeps_their_comments():
    start = "tasks: {}\nworkflows:\n  a:\n    steps:\n"
    text = start + "    - one  # First.\n    # Why two.\n    - two\n    reviews: 1\n"
    assert edit(text, {"workflows.a.steps": ["two", "three", "one"]}) == (
        start + "    # Why two.\n    - two\n    - three\n    - one  # First.\n    reviews: 1\n"
    )


def test_what_it_looks_like():
    assert differing(TEXTS["own"], edit(TEXTS["own"], {"max_parallel": 2})) == (
        [],
        ["max_parallel: 2\n"],
    )
    gone, came = differing(TEXTS["own"], edit(TEXTS["own"], {"wake_lead_minutes": None}))
    assert gone == [
        "wake_lead_minutes: 30           # While cards are open and something changed or an agent "
        "works.\n"
    ]
    assert came == ["# While cards are open and something changed or an agent works.\n"]
    new = {"tasks.implement.effort": "high", "tasks.implement.model": "gpt-6"}
    assert "\n    provider: codex\n    model: gpt-6\n    effort: high\n    mode: auto-a" in edit(
        TEXTS["example"], new
    )
    flow = edit(TASKS, new | {"workflows.change.reviews": 0})
    assert "implement: {provider: codex, model: gpt-6, effort: high, instructions: Build" in flow
    assert "change: {steps: [ready-check, implement, review], reviews: 0}" in flow
    assert edit(flow, dict.fromkeys(new) | {"workflows.change.reviews": None}) == TASKS


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("    max_review_rounds: 3  # Enough.\n", "    reviews: 1  # Enough.\n"),
        (
            "    max_review_rounds: 3\n    # Once:\n    check_once: [review]  # Yes.\n",
            "    reviews: 1\n    # Once:\n    # Yes.\n",
        ),
        ("    check_once:\n      - review\n", "    reviews: 1\n"),
        ("    check_once:\n    - review\n    max_review_rounds: 3\n", "    reviews: 1\n"),
    ],
)
def test_reviews_replaces_the_older_keys(before, after):
    line = next(x for x in TEXTS["example"].splitlines(True) if x.startswith("    reviews: 2 "))
    text = TEXTS["example"].replace(line, before)
    assert before in text
    assert edit(text, {"workflows.feature.reviews": 1}) == text.replace(before, after)
    inside = TASKS.replace("review]}", "review], check_once: [review], max_review_rounds: 2}")
    assert "review], reviews: 1}" in edit(inside, {"workflows.change.reviews": 1})


@pytest.mark.parametrize("which", ["example", "flow"])  # A line each, and all in one line.
def test_any_text_is_written_so_that_it_loads_the_same(which):
    for value in (
        "a: b",
        "yes",
        "1.5",
        "a #b",
        "[x",
        "ä 🤖",
        "'\"",
        "two\nlines",
        "a, b",
        "x" * 300,
    ):
        text = edit(TEXTS[which], {"tasks.implement.model": value})
        assert yaml.safe_load(text)["tasks"]["implement"]["model"] == value


def test_steps_in_brackets_keep_their_comments():
    text = """tasks: {a: {provider: codex}}
workflows:
  x:
    steps: [ # All of it.
      a, # First.
      # Above b.
      'b',
      c # Last.
      # The end.
    ]
    then: y
"""
    changed = tasks_file.edit(text, {"workflows.x.steps": ["c", "d", "a", "b"]})
    assert (
        changed
        == """tasks: {a: {provider: codex}}
workflows:
  x:
    steps: [ # All of it.
      c, # Last.
      d,
      a, # First.
      # Above b.
      'b',
      # The end.
    ]
    then: y
"""
    )


def test_the_quotes_and_line_ends_of_a_file_stay():
    text = TASKS.replace("{provider: codex, i", '{provider: "codex", model: "gpt-5", i')
    assert 'model: "gpt-6", i' in edit(text, {"tasks.implement.model": "gpt-6"})
    windows = TEXTS["example"].replace("\n", "\r\n")
    changed = edit(windows, {"wake_lead_minutes": 5, "tasks.review.model": "gpt-6"})
    assert changed.count("\n") == changed.count("\r\n") == windows.count("\n") + 2
    assert edit(changed, {"wake_lead_minutes": None, "tasks.review.model": None}) == windows


def test_a_file_without_a_last_line_end_and_one_with_only_mappings():
    text = (
        "tracker: {kind: gitlab, repo: a/b}\ntasks:\n  a:\n    instructions: x\n    provider: codex"
    )
    assert edit(text, {"tasks.a.model": "gpt-6"}) == f"{text}\n    model: gpt-6"
    assert edit(text, {"max_parallel": 2}) == f"max_parallel: 2\n{text}"
    comma = "tasks: {a: {provider: codex, instructions: x,}, }\n"
    added = edit(comma, {"tasks.a.model": "gpt-6"})
    assert "provider: codex, model: gpt-6, instructions" in added
    last = "tasks: {a: {provider: codex, model: gpt-6 }}\n"
    assert yaml.safe_load(edit(last, {"tasks.a.model": None})) == {
        "tasks": {"a": {"provider": "codex"}}
    }


@pytest.mark.parametrize(
    "tasks",
    [
        "{a: {provider: codex, model: &m gpt-5}, b: {provider: codex, model: *m}}",
        "{a: {provider: codex, model: gpt-5, effort: &m low}, b: {provider: codex, model: *m}}",
        "{a: &t {provider: codex, model: gpt-5}, b: *t}",
        "{a: &t {provider: codex, model: gpt-5}, b: {<<: *t}}",
    ],
)
@pytest.mark.parametrize("value", ["gpt-6", None])
def test_a_shared_value_is_refused(tasks, value):
    text = f"tasks: {tasks}\n"
    names = [f"tasks.{x}.model" for x in "ab"]
    refused = 0
    for name in names:
        try:
            changed = yaml.safe_load(edit(text, {name: value}))["tasks"]
        except TaskError as error:
            assert "by hand" in str(error)
            refused += 1
        else:  # Its own value over a merged one.
            before = yaml.safe_load(text)["tasks"]
            other = "a" if name == names[1] else "b"
            assert changed[other] == before[other]
            assert changed[name[6]].get("model") == value
    assert refused >= 1


# The file itself.


def test_writing_keeps_the_permissions_and_a_symbolic_link(tmp_path):
    (tmp_path / "real").mkdir()
    real, link = tmp_path / "real" / "own.yaml", tmp_path / "tasks.yaml"
    real.write_bytes(b"a: 1\r\n")
    real.chmod(0o640)
    link.symlink_to(real)
    assert tasks_file.read(link) == "a: 1\r\n"
    tasks_file.replace(link, "a: ä\r\n")
    assert link.is_symlink() and real.read_bytes() == "a: ä\r\n".encode()
    assert real.stat().st_mode & 0o777 == 0o640
    assert [x.name for x in real.parent.iterdir()] == ["own.yaml"]


@pytest.mark.skipif(os.getuid() == 0, reason="root can write everything")
@pytest.mark.parametrize("which", ["file", "folder"])
def test_a_file_that_cant_be_written(tmp_path, which):
    path = tmp_path / "in" / "tasks.yaml"
    path.parent.mkdir()
    path.write_text("a: 1\n")
    closed = path if which == "file" else path.parent
    closed.chmod(0o444 if which == "file" else 0o555)
    try:
        with pytest.raises(TaskError, match="can't be written"):
            tasks_file.replace(path, "a: 2\n")
        assert path.read_text() == "a: 1\n" and len(list(path.parent.iterdir())) == 1
    finally:
        closed.chmod(0o755)


def test_a_file_that_was_replaced_counts_as_written(tmp_path, monkeypatch):
    """Or the page would say it isn't saved, and t3rig would go on with the old one."""
    path, sync = tmp_path / "tasks.yaml", os.fsync

    def broken(handle):
        if stat.S_ISDIR(os.fstat(handle).st_mode):
            raise OSError("no room")
        sync(handle)

    monkeypatch.setattr(os, "fsync", broken)
    tasks_file.write(path, b"new")
    assert path.read_bytes() == b"new"


def test_the_lock_is_for_one_at_a_time(tmp_path):
    inside, most = [], []

    def work():
        with tasks_file.locked(tmp_path / "state" / "runs.json"):
            inside.append(1)
            most.append(len(inside))
            threading.Event().wait(0.02)
            inside.pop()

    threads = [threading.Thread(target=work) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most == [1] * 5


def test_a_project_knows_its_file():
    assert load_project(EXAMPLE).source == EXAMPLE.absolute()
