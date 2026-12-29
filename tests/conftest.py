import pytest


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    """Whether `glab` and `gh` are installed here changes nothing: these programs count as such."""
    programs = {"glab", "gh"}
    monkeypatch.setattr("t3rig.cli.which", lambda name: name if name in programs else None)
    return programs
