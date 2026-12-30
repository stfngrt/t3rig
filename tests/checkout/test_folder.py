"""Going live and going back keep the settings that were changed in tasks.yaml and aren't committed.
git is real, with a local remote."""

import subprocess
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from t3rig import update
from t3rig.checkout import folder
from t3rig.checkout.folder import finish_all, load, replaced_file, restore
from t3rig.config import settings, tasks_file
from t3rig.config.project import load_project
from t3rig.pages.app import create_app
from t3rig.pages.page import BoardServer
from t3rig.store.state import load_state, save_state
from t3rig.t3.threads import TaskError
from t3rig.work.scheduler import state_file
from tests.work.test_merge_requests import (  # noqa: F401
    TASKS,
    build,
    git,
    live_rig,
    merge,
    replace_scheduler,
    rig,
    to_lead,
    worktree,
)
from tests.work.test_pause import CHANGE


@pytest.fixture
def ready(rig):  # noqa: F811
    """A merged card, with nothing live yet."""
    rig.went = live_rig(rig)
    rig.tasks, rig.polled = rig.main / "tasks.yaml", True
    return rig


# What only a person changes: the page can't.
BY_HAND = ("instructions: Build it.", "skills: [], instructions: Build it.")


def save(r, **changes):
    settings.change(r, {name.replace("__", "."): value for name, value in changes.items()})


def merged_with(r, new=None):
    """Card 1 is built and merged, with this tasks.yaml."""
    tree = worktree(r)
    if new is not None:
        (tree / "tasks.yaml").write_text(new)
    build(r)
    merge(r)


def is_live(r):
    r.tick()
    assert r.went.exists(), r.board.notes["1"][-1]
    assert git(r.main, "rev-parse", "HEAD") == git(r.main, "rev-parse", "origin/main")


def stopped(r):
    """Going live stopped before the folder was touched. Returns why."""
    before, text = git(r.main, "rev-parse", "HEAD"), r.tasks.read_bytes()
    r.tick()
    assert r.board.rows["1"].state == "blocked" and not r.went.exists()
    assert (git(r.main, "rev-parse", "HEAD"), r.tasks.read_bytes()) == (before, text)
    return r.board.notes["1"][-1]


# Forwards.


@pytest.mark.parametrize("staged", [False, True])
def test_a_merge_that_doesnt_touch_the_file_leaves_it(ready, staged):
    save(ready, max_parallel=3)
    text = ready.tasks.read_text() + "# Mine.\n"
    ready.tasks.write_text(text)
    if staged:
        git(ready.main, "add", "tasks.yaml")
    merged_with(ready)
    is_live(ready)
    assert ready.tasks.read_text() == text
    assert to_lead(ready)[-1] == "t3rig: card #1 is now in Done. url"


def test_a_merge_that_changes_the_file_gets_the_settings_again(ready):
    ready.tasks.chmod(0o600)
    save(ready, max_parallel=3, tasks__implement__model="gpt-6")
    merged_with(ready, TASKS.replace("Review it.", "Review it well.") + "wake_lead_minutes: 9\n")
    is_live(ready)
    text = ready.tasks.read_text()
    assert "Review it well." in text and "max_parallel: 3" in text
    assert "implement: {provider: codex, model: gpt-6, " in text and "wake_lead_minutes: 9" in text
    assert ready.tasks.stat().st_mode & 0o777 == 0o600
    assert to_lead(ready)[-1] == "t3rig: card #1 is now in Done. url"  # Nothing to decide.
    assert git(ready.main, "status", "--porcelain") == "M tasks.yaml"


def test_the_pages_value_wins_and_the_lead_hears_of_it(ready):
    save(ready, max_parallel=3)
    merged_with(ready, TASKS.replace("max_parallel: 1", "max_parallel: 2"))
    is_live(ready)
    assert "max_parallel: 3" in ready.tasks.read_text()
    said = to_lead(ready)[-1]
    assert "the page's value stays: max_parallel is 3, and the merge's is 2." in said


ROLE = {"provider": "codex", "instructions": "Look at the UI:\n\n# Twice."}


def test_whole_roles_and_workflows_from_the_page_are_kept(ready):
    """Also a change of the same field and of another one of the same role."""
    settings.create(ready, "tasks", "a.model", ROLE)
    settings.create(ready, "workflows", "ui", {"steps": ["a.model", "implement", "review"]})
    settings.remove(ready, "workflows", "plan")
    save(ready, tasks__implement__instructions="Build it my way.", tasks__plan__model="gpt-6")
    merged_with(
        ready,
        TASKS.replace("Build it.", "Build it well.")
        .replace("Plan it.", "Plan it well.")
        .replace("plan: {steps: [plan]}", "plan: {steps: [implement, plan]}"),
    )
    is_live(ready)
    project = load_project(ready.tasks)
    assert project.tasks["a.model"].instructions == ROLE["instructions"]
    assert project.workflows["ui"].steps == ("a.model", "implement", "review")
    assert project.tasks["implement"].instructions == "Build it my way."
    assert project.tasks["plan"].instructions == "Plan it well."
    assert project.tasks["plan"].model == "gpt-6" and "plan" not in project.workflows
    said = to_lead(ready)[-1]
    assert "instructions is Build it my way., and the merge's is Build it well." in said
    assert "The merge changed the workflow plan, which was removed on the page" in said


def test_a_merge_that_removes_a_role_the_page_uses_stops_going_live(ready):
    settings.create(ready, "workflows", "ui", {"steps": ["plan", "implement"]})
    old = "  plan: {provider: codex, waits: true, instructions: Plan it.}\n"
    merged_with(ready, TASKS.replace(old, "").replace("  plan: {steps: [plan]}\n", ""))
    assert "ui: steps must list known tasks, and there's no plan" in stopped(ready)


@pytest.mark.parametrize("name", ["ui", "UI"])
def test_a_merge_that_adds_a_role_with_the_same_name_stops_going_live(ready, name):
    settings.create(ready, "tasks", "ui", ROLE)
    new = f"  {name}: {{provider: codex, instructions: Other.}}\nworkflows:\n"
    merged_with(ready, TASKS.replace("workflows:\n", new))
    assert f"the merge adds the role {name}, and the page has added another" in stopped(ready)


def test_a_name_whose_case_was_changed_on_the_page_doesnt_stop_going_live(ready):
    settings.create(ready, "workflows", "New", {"steps": ["plan"]}, copy="plan")
    settings.remove(ready, "workflows", "plan")
    settings.create(ready, "workflows", "Plan", {}, copy="New")
    settings.remove(ready, "workflows", "New")
    merged_with(ready, TASKS.replace("Review it.", "Review it well."))
    is_live(ready)
    project = load_project(ready.tasks)
    assert "Plan" in project.workflows and "plan" not in project.workflows
    assert "Review it well." in ready.tasks.read_text()


def test_a_number_of_reviews_left_without_checks_stays_and_is_listed(ready):
    settings.change(
        ready,
        {"workflows.plan.steps": ["plan", "implement", "review"], "workflows.plan.reviews": 0},
    )
    settings.change(ready, {"workflows.plan.steps": ["plan"]})
    merged_with(ready, TASKS.replace("Review it.", "Review it well."))
    is_live(ready)
    changes = settings.view(replace_scheduler(ready))["changes"]
    assert [x["name"] for x in changes["fields"]] == ["workflows.plan.reviews"]


def test_after_the_pages_role_is_merged_nothing_is_left_over(ready):
    settings.create(ready, "tasks", "ui", ROLE)
    settings.remove(ready, "workflows", "plan")
    merged_with(ready, ready.tasks.read_text())
    is_live(ready)
    assert git(ready.main, "status", "--porcelain") == ""


def test_whole_ones_saved_after_the_merge_survive_going_back(ready):
    settings.create(ready, "tasks", "first", ROLE)
    merged_with(ready, TASKS.replace("Review it.", "Review it well."))
    is_live(ready)
    new = replace_scheduler(ready)
    new.project, new.polled = load_project(ready.tasks), True
    settings.create(new, "tasks", "second", ROLE | {"returns_to": "first"})
    settings.create(new, "workflows", "both", {"steps": ["first", "second"], "reviews": 3})
    settings.remove(new, "workflows", "plan")
    assert go_back(ready) == []
    project = load_project(ready.tasks)
    assert {"first", "second"} <= project.tasks.keys() and "plan" not in project.workflows
    assert project.workflows["both"].reviews == 3
    assert project.tasks["review"].instructions == "Review it."


def test_a_comment_that_going_back_moved_isnt_blamed_on_a_person(ready):
    text = TASKS.replace("max_parallel: 1\n", "max_parallel: 1\nwake_lead_minutes: 30  # Why.\n")
    ready.tasks.write_text(text)
    git(ready.main, "commit", "-qam", "wake")
    git(ready.main, "push", "-q", "origin", "main")
    ready.project = replace(load_project(ready.tasks), go_live=ready.project.go_live)
    save(ready, wake_lead_minutes=None)
    settings.go_back(ready, "wake_lead_minutes")
    new = text.replace("Review it.", "Review it well.")
    merged_with(ready, new)
    is_live(ready)
    assert ready.tasks.read_text() == new
    said = to_lead(ready)[-1]
    assert "by hand" not in said and "Comments or the layout" in said


@pytest.mark.parametrize("which", ["workflow", "check"])
def test_a_setting_whose_place_is_gone_is_left_out(ready, which):
    more = "  extra: {steps: [implement, review]}\n"
    ready.tasks.write_text(TASKS + more)
    git(ready.main, "commit", "-qam", "extra")
    git(ready.main, "push", "-q", "origin", "main")
    ready.project = replace(load_project(ready.tasks), go_live=ready.project.go_live)
    save(ready, workflows__extra__reviews=5)
    new = TASKS if which == "workflow" else TASKS + more.replace(", review", "")
    merged_with(ready, new)
    is_live(ready)
    assert ready.tasks.read_text() == new
    assert "left out: workflows.extra.reviews is 5." in to_lead(ready)[-1]


def test_an_edit_by_hand_stops_only_a_merge_that_changes_the_file(ready):
    save(ready, max_parallel=3)
    ready.tasks.write_text(ready.tasks.read_text().replace(*BY_HAND))
    merged_with(ready, TASKS.replace("Review it.", "Review it well."))
    why = stopped(ready)
    assert "aren't settings of the page: tasks.implement.skills. Commit" in why
    ready.tasks.write_text(ready.tasks.read_text().replace(*BY_HAND[::-1]))
    ready.board.rows["1"] = replace(ready.board.rows["1"], state="ready")
    is_live(ready)
    assert "max_parallel: 3" in ready.tasks.read_text()


def test_an_edit_by_hand_that_the_merge_has_too_is_no_reason_to_stop(ready):
    new = TASKS.replace(*BY_HAND)
    ready.tasks.write_text(new)
    save(ready, max_parallel=3)
    merged_with(ready, new)
    is_live(ready)
    assert ready.tasks.read_text() == new.replace("max_parallel: 1", "max_parallel: 3")


def test_comments_by_hand_are_replaced_and_the_file_from_before_is_kept(ready):
    own = f"# Mine.\n{TASKS}"
    ready.tasks.write_text(own)
    new = TASKS.replace("Review it.", "Review it well.")
    merged_with(ready, new)
    is_live(ready)
    assert ready.tasks.read_text() == new and replaced_file(ready.path).read_text() == own
    assert replaced_file(ready.path).name in to_lead(ready)[-1]


@pytest.mark.parametrize(
    ("saved", "new", "why"),
    [
        (
            {"tasks__plan__effort": "high"},
            TASKS.replace("model: gpt-5, ", ""),
            "breaks a rule: plan: effort needs a model",
        ),
        ({"max_parallel": 3}, f"worktrees: false\n{TASKS}", "needs worktrees"),
        ({"max_parallel": 3}, "", "removes tasks.yaml"),
        ({"max_parallel": 3}, "{", "can't be read"),
    ],
)
def test_what_cant_be_put_together_stops_going_live(ready, saved, new, why):
    text = TASKS.replace("plan: {provider: codex, ", "plan: {provider: codex, model: gpt-5, ")
    ready.tasks.write_text(text)
    git(ready.main, "commit", "-qam", "a model")
    git(ready.main, "push", "-q", "origin", "main")
    ready.project = replace(load_project(ready.tasks), go_live=ready.project.go_live)
    save(ready, **saved)
    tree = worktree(ready)
    if not new:
        (tree / "tasks.yaml").unlink()
    else:
        (tree / "tasks.yaml").write_text(new)
    if "worktrees" in new:
        new = new.replace("merge_requests: true", "").replace(", approve: Approve", "")
        (tree / "tasks.yaml").write_text(new)
    build(ready)
    merge(ready)
    assert why in stopped(ready)


def test_a_merged_file_that_only_the_new_version_understands_goes_live(ready):
    save(ready, max_parallel=3)
    merged_with(ready, TASKS + "new_key: 1\n")
    is_live(ready)
    assert "max_parallel: 3" in ready.tasks.read_text() and "new_key: 1" in ready.tasks.read_text()


@pytest.mark.parametrize("own", ["{", TASKS.replace("max_parallel: 1", "max_parallel: 0")])
def test_a_file_that_was_broken_by_hand_never_goes_live(ready, own):
    """Restarting t3rig with it would fail, also after going back."""
    ready.tasks.write_text(own)
    merged_with(ready)
    assert "t3rig can't use it" in stopped(ready)


def test_a_skill_that_comes_with_the_merge_is_there(ready):
    save(ready, max_parallel=3)
    tree = worktree(ready)
    (tree / "skill.md").write_text("Do it well.")
    merged_with(ready, TASKS.replace("implement: {", "implement: {skills: [skill.md], "))
    is_live(ready)


@pytest.mark.parametrize("other", ["file", "deleted", "untracked tasks"])
def test_any_other_change_still_stops_it(ready, other):
    save(ready, max_parallel=3)
    merged_with(ready, TASKS + "# New.\n")
    if other == "file":
        (ready.main / "mine.txt").write_text("mine")
    elif other == "deleted":
        ready.tasks.unlink()
        ready.tick()
        assert ready.board.rows["1"].state == "blocked" and not ready.went.exists()
        return
    else:
        git(ready.main, "rm", "-q", "--cached", "tasks.yaml")
    assert "changes that aren't committed" in stopped(ready)


def test_a_left_over_of_a_crash_while_writing_stops_nothing(ready):
    save(ready, max_parallel=3)
    tasks_file.beside(ready.tasks).write_text("half")
    merged_with(ready, TASKS + "# New.\n")
    is_live(ready)
    assert not tasks_file.beside(ready.tasks).exists()


def test_a_tasks_yaml_elsewhere_changes_nothing(ready, tmp_path):
    """Then only the folder counts, as always."""
    away = tmp_path / "away.yaml"
    away.write_text(f"cwd: {ready.main}\n{TASKS}")
    ready.project = replace(load_project(away), go_live=ready.project.go_live)
    save(ready, max_parallel=3)
    merged_with(ready, TASKS + "# New.\n")
    is_live(ready)
    assert "max_parallel: 3" in away.read_text() and ready.tasks.read_text() == TASKS + "# New.\n"


# Back.


def go_back(r):
    before = r.runs["1"]["live"]["before"] if "1" in r.runs else load(r.path)["before"]
    notes = restore(r.main, r.path, before)
    assert git(r.main, "rev-parse", "HEAD") == before
    return notes


MERGES = {  # What a merge does to tasks.yaml.
    "untouched": None,
    "changed": TASKS.replace("Review it.", "Review it well."),
    "the same setting": TASKS.replace("max_parallel: 1", "max_parallel: 2"),
}


@pytest.mark.parametrize(
    ("which", "own"),
    [
        ("untouched", "comment"),
        ("changed", "clean"),
        ("changed", "comment"),
        ("the same setting", "setting"),
    ],
)
def test_going_back_brings_back_the_file_exactly(ready, which, own):
    ready.tasks.chmod(0o640)
    if own != "clean":
        save(ready, max_parallel=3)
    if own == "comment":
        ready.tasks.write_text(ready.tasks.read_text() + "# Mine.")
    text = ready.tasks.read_bytes()
    merged_with(ready, MERGES[which])
    is_live(ready)
    assert go_back(ready) == []
    assert ready.tasks.read_bytes() == text and ready.tasks.stat().st_mode & 0o777 == 0o640
    assert git(ready.main, "status", "--porcelain") == ("" if own == "clean" else "M tasks.yaml")
    assert not (ready.main / "feature-1.txt").exists()


@pytest.mark.parametrize("which", ["untouched", "changed"])
def test_what_was_saved_after_the_merge_is_set_again(ready, which):
    save(ready, max_parallel=3)
    merged_with(ready, MERGES[which])
    is_live(ready)
    new = replace_scheduler(ready)
    new.project = load_project(ready.tasks)
    save(new, max_parallel=4, tasks__implement__model="gpt-6")
    assert go_back(ready) == []
    known = settings.settings(load_project(ready.tasks))
    assert (known["max_parallel"], known["tasks.implement.model"]) == (4, "gpt-6")
    assert "Review it well." not in ready.tasks.read_text()


def test_what_no_longer_fits_is_named(ready):
    new = TASKS.replace("  plan: {steps", "  more: {steps: [implement, review]}\n  plan: {steps")
    merged_with(ready, new.replace("provider: codex, i", "provider: codex, model: gpt-5, i"))
    is_live(ready)
    fresh = replace_scheduler(ready)
    fresh.project = load_project(ready.tasks)
    save(fresh, workflows__more__reviews=1, tasks__implement__effort="high", max_parallel=2)
    ready.tasks.write_text(ready.tasks.read_text().replace(*BY_HAND))
    changed = ready.tasks.read_text()
    said = " ".join(go_back(ready))
    assert "doesn't fit the version before: workflows.more.reviews is 1." in said
    assert "tasks.implement.effort is high. implement: effort needs a model." in said
    assert "by hand" in said and replaced_file(ready.path).read_text() == changed
    assert ready.tasks.read_text() == TASKS.replace("max_parallel: 1", "max_parallel: 2")


def test_a_broken_file_after_the_merge_doesnt_stop_going_back(ready):
    save(ready, max_parallel=3)
    text = ready.tasks.read_text()
    merged_with(ready, MERGES["changed"])
    is_live(ready)
    for broken in (b"{", b"\xff"):
        ready.tasks.write_bytes(broken)
        record = load(ready.path)
        assert "couldn't be read" in go_back(ready)[0]
        assert ready.tasks.read_text() == text and replaced_file(ready.path).read_bytes() == broken
        folder.keep(ready.path, record)  # Once more.


def test_a_second_try_goes_back_to_the_file_from_before_the_first(ready):
    live_rig(ready, run="test -e ../fixed && echo live >> ../went-live")
    save(ready, max_parallel=3)
    first = git(ready.main, "rev-parse", "HEAD")
    merged_with(ready, MERGES["changed"])
    ready.tick()
    assert ready.board.rows["1"].state == "blocked"
    save(ready, wake_lead_minutes=7)  # After the first try.
    tree = worktree(ready)
    (tree / "tasks.yaml").write_text(MERGES["changed"].replace("Ask first.", "Ask me first."))
    git(tree, "commit", "-qam", "more")
    git(tree, "push", "-q", "origin", "issue-1:main")
    (ready.main.parent / "fixed").write_text("")
    ready.board.rows["1"] = replace(ready.board.rows["1"], state="ready")
    is_live(ready)
    text = ready.tasks.read_text()
    assert "Ask me first." in text and "max_parallel: 3" in text and "wake_lead_minutes: 7" in text
    assert restore(ready.main, ready.path, first) == []
    text = ready.tasks.read_text()
    assert text.replace("wake_lead_minutes: 7\n", "").replace("parallel: 3", "parallel: 1") == TASKS


def test_going_back_fails_with_another_changed_file_and_loses_nothing(ready):
    save(ready, max_parallel=3)
    merged_with(ready, MERGES["changed"])
    is_live(ready)
    text, before = ready.tasks.read_text(), load(ready.path)["before"]
    (ready.main / "feature-1.txt").write_text("changed by hand\n")
    with pytest.raises(subprocess.CalledProcessError):
        restore(ready.main, ready.path, before)
    assert ready.tasks.read_text() == text


def test_going_back_leaves_a_tasks_yaml_elsewhere_alone(ready, tmp_path):
    away = tmp_path / "away.yaml"
    away.write_text(f"cwd: {ready.main}\n{TASKS}")
    ready.project = replace(load_project(away), go_live=ready.project.go_live)
    merged_with(ready, MERGES["changed"])
    is_live(ready)
    save(ready, max_parallel=3)
    away.write_text(away.read_text().replace("Ask first.", "Ask me."))
    text = away.read_text()
    assert go_back(ready) == [] and away.read_text() == text
    assert ready.tasks.read_text() == TASKS


# A stop at any moment.


class Crash(BaseException):
    pass


def crashing(monkeypatch, at):
    """t3rig dies right before the `at`th thing that this does to the disk. Counts them."""
    count = [0]

    def before(module, name, counts):
        real = getattr(module, name)

        def step(*args, **options):
            if counts(args):
                count[0] += 1
                if count[0] == at:
                    raise Crash
            return real(*args, **options)

        monkeypatch.setattr(module, name, step)

    before(folder, "write", lambda args: True)
    before(folder, "_git", lambda args: {"checkout", "merge"} & set(args))
    before(folder, "run_git", lambda args: True)
    return count


@pytest.mark.parametrize("way", ["there", "back"])
def test_a_stop_at_any_moment_loses_nothing(ready, monkeypatch, way):
    save(ready, max_parallel=3)
    own = ready.tasks.read_bytes()
    merged_with(ready, MERGES["changed"])
    git(ready.main, "fetch", "-q")
    before, target = (git(ready.main, "rev-parse", x) for x in ("HEAD", "origin/main"))
    new = MERGES["changed"].replace("max_parallel: 1", "max_parallel: 3").encode()

    def there():
        assert folder.merge(ready.main, ready.tasks, ready.path, target, before) == (None, [])

    def back():
        assert restore(ready.main, ready.path, before) == []

    seen = set()
    for at in range(1, 30):
        if way == "back":
            there()
        with monkeypatch.context() as patch:
            count = crashing(patch, at)
            try:
                {"there": there, "back": back}[way]()
                died = False
            except Crash:
                died = True
        finish_all(ready.tasks, ready.path.parent)  # The next start.
        head = git(ready.main, "rev-parse", "HEAD")
        seen.add((died, head == target))
        assert ready.tasks.read_bytes() == (new if head == target else own), at
        assert git(ready.main, "status", "--porcelain") == "M tasks.yaml"
        there()  # It can always go on from there.
        assert ready.tasks.read_bytes() == new
        back()
        assert ready.tasks.read_bytes() == own
        if not died:
            assert count[0] >= 5
            break
    assert {(True, False), (True, True)} <= seen


def test_a_folder_that_moved_on_after_a_stop_is_left_alone(ready, monkeypatch, capsys):
    save(ready, max_parallel=3)
    own = ready.tasks.read_text()
    merged_with(ready, MERGES["changed"])
    monkeypatch.setattr(folder, "forward", lambda *args: (_ for _ in ()).throw(Crash))
    monkeypatch.setattr(folder, "finish", lambda state: None)
    with pytest.raises(Crash):
        ready.tick()
    monkeypatch.undo()
    git(ready.main, "commit", "-q", "--allow-empty", "-m", "by hand")
    finish_all(ready.tasks, ready.path.parent)
    assert ready.tasks.read_text() == TASKS and replaced_file(ready.path).read_text() == own
    assert str(replaced_file(ready.path)) in capsys.readouterr().out


# The lead's command, and the helper.


@pytest.fixture
def pulls(ready, monkeypatch, capsys):
    """`t3rig.update pull` in the main folder. Returns its status and what it printed."""
    ready.path = state_file(ready.project)

    def pull():
        monkeypatch.chdir(ready.main)
        code = update.main(["pull"])
        said = capsys.readouterr()
        return code, said.out + said.err

    return pull


def test_the_lead_brings_the_main_folder_up_to_date(ready, pulls):
    save(ready, max_parallel=3)
    tree = worktree(ready)
    (tree / "tasks.yaml").write_text(TASKS.replace("max_parallel: 1", "max_parallel: 2"))
    git(tree, "commit", "-qam", "a setting")
    git(tree, "push", "-q", "origin", "issue-1:main")
    code, said = pulls()
    assert code == 0 and "the page's value stays: max_parallel is 3" in said
    assert git(ready.main, "rev-parse", "HEAD") == git(tree, "rev-parse", "HEAD")
    assert "as before" in pulls()[1]
    (ready.main / "mine.txt").write_text("mine")
    code, said = pulls()
    assert code == 1 and "aren't committed" in said


@pytest.mark.parametrize("state", ["approve", "blocked"])
def test_the_lead_waits_while_a_card_is_going_live(ready, pulls, state):
    first = git(ready.main, "rev-parse", "HEAD")
    run = {"state": state, "live": {"phase": "running", "before": first, "at": "x"}}
    save_state(ready.path, {"runs": {"1": run}})
    code, said = pulls()
    assert (code, "going live just now" in said) == (
        (1, True) if state == "approve" else (0, False)
    )


def test_the_command_that_goes_live_hears_where_tasks_yaml_is(ready):
    live_rig(ready, run='echo "$T3RIG_TASKS" > ../went-live')
    merged_with(ready)
    is_live(ready)
    assert ready.went.read_text().strip() == str(ready.tasks)


def test_what_no_longer_fits_reaches_the_lead(ready, monkeypatch):
    """The helper takes the new version back, and what was changed by hand since goes with it."""
    merged_with(ready, MERGES["changed"])
    is_live(ready)
    record, told = load(ready.path), []
    ready.tasks.write_text(ready.tasks.read_text().replace(*BY_HAND))
    monkeypatch.setattr(update, "systemctl", lambda verb, service: lambda: None)
    monkeypatch.setattr(update, "tell_lead", lambda state: told.append)
    args = ["run", "--service=x", "--card=1", f"--state={ready.path}", f"--main={ready.main}"]
    args += [f"--before={record['before']}", f"--after={record['after']}", "--wait=0.1"]
    assert update.main(args) == 0
    assert load_state(update.result_file(ready.path))["result"] == "restored"
    assert told[0].startswith("t3rig: its new version") and "by hand" in told[0]


# The page.


def page(r):
    app = create_app(BoardServer(r, 30))
    return TestClient(app, base_url="http://127.0.0.1", headers=CHANGE)


def test_the_page_shows_what_isnt_in_git_and_goes_back(ready):
    client = page(ready)
    assert "Not in git yet" not in client.get("/settings").text
    save(ready, max_parallel=3, tasks__implement__model="gpt-6", workflows__change__reviews=0)
    shown = client.get("/settings").text
    assert shown.count("Not in git yet.") == shown.count("data-back=") == 3
    assert "Not in git yet (3)" in shown
    assert "In git: 1" in shown and "In git: T3&#39;s default" in shown and "In git: 2" in shown
    for name in ("max_parallel", "tasks.implement.model", "workflows.change.reviews"):
        answer = client.post("/api/settings/back", json={"setting": name})
        assert answer.status_code == 200, answer.text
    assert ready.tasks.read_text() == TASKS
    assert ready.project.parallel == 1 and ready.project.tasks["implement"].model is None
    assert "Not in git yet" not in client.get("/settings").text


@pytest.mark.parametrize("without", ["git", "file", "commit"])
def test_without_git_nothing_is_said_about_it(ready, without):
    if without == "git":
        (ready.main / ".git").rename(ready.main / "git")
    elif without == "file":
        git(ready.main, "rm", "-q", "--cached", "tasks.yaml")
        git(ready.main, "commit", "-qm", "without")
    else:
        (ready.main / "tasks.yaml").write_text("{")
        git(ready.main, "commit", "-qam", "broken")
        ready.tasks.write_text(TASKS)
    save(ready, max_parallel=3)
    assert "Not in git yet" not in page(ready).get("/settings").text
    with pytest.raises(TaskError, match="to go back to"):
        settings.go_back(ready, "max_parallel")


def test_a_save_waits_while_the_folder_is_updated(ready, monkeypatch):
    """And never for a command that goes live."""
    from threading import Event, Thread

    save(ready, max_parallel=3)
    merged_with(ready, MERGES["changed"])
    inside, go_on, forward = Event(), Event(), folder.forward
    monkeypatch.setattr(
        folder, "forward", lambda *args: (inside.set(), go_on.wait(10), forward(*args))[-1]
    )
    poll = Thread(target=ready.tick)
    poll.start()
    assert inside.wait(10)
    saving = Thread(target=save, args=(ready,), kwargs={"max_parallel": 4})
    saving.start()
    saving.join(0.3)
    assert saving.is_alive() and "max_parallel: 1" in ready.tasks.read_text()
    go_on.set()
    saving.join(10)
    poll.join(20)
    assert "max_parallel: 4" in ready.tasks.read_text()
    assert "Review it well." in ready.tasks.read_text()
