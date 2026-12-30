"""The example files that the docs tell people to copy."""

from pathlib import Path

from t3rig.config.project import load_project

START = Path("examples/start.yaml")


def test_the_file_of_the_guide_does_what_the_guide_shows():
    project = load_project(START)
    assert project.default == "change" and set(project.workflows) == {
        "small",
        "change",
        "careful",
        "spec",
    }
    assert not project.faults()
    assert project.merge_requests and "approve" in project.tracker.states
    assert project.tasks["implement"].talks and project.tasks["spec"].writes_spec
    used = {step for flow in project.workflows.values() for step in flow.steps}
    assert used | {"paper"} == set(project.tasks)  # Every role has its instructions, and a use.
    assert {task.mode for task in project.tasks.values()} == {"auto"}  # As the guide signs in.
