import json
import os
import time
from pathlib import Path

import pytest

from t3rig import folder, tasks_file

REPOSITORY = Path(__file__).parents[1]


@pytest.fixture(autouse=True)
def own_files(monkeypatch):
    """No test writes this repository's files, such as its tasks.yaml."""
    write = tasks_file.write

    def guarded(path, *args):
        assert not path.resolve().is_relative_to(REPOSITORY), f"a test would write {path}"
        write(path, *args)

    for module in (tasks_file, folder):
        monkeypatch.setattr(module, "write", guarded)


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    """Whether `glab` and `gh` are installed here changes nothing: these programs count as such."""
    programs = {"glab", "gh"}
    monkeypatch.setattr("t3rig.cli.which", lambda name: name if name in programs else None)
    return programs


@pytest.fixture(autouse=True)
def credential(tmp_path_factory, monkeypatch):
    """No test reads or changes the real T3 sign-in, or reaches the real T3. Each has a home of its
    own, where t3rig is signed in for 30 days, and a `t3` that only fails."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("T3CODE_HOME", str(home / "t3"))
    t3 = home / "bin" / "t3"
    t3.parent.mkdir()
    t3.write_text("#!/bin/sh\necho 'tests have no T3' >&2\nexit 1\n")
    t3.chmod(0o755)
    monkeypatch.setenv("PATH", f"{t3.parent}:{os.environ['PATH']}")
    path = home / "config" / "t3rig" / "credentials.json"
    path.parent.mkdir(parents=True)
    path.touch(mode=0o600)
    record = {"origin": "http://t3.invalid", "access_token": "old-token", "access": "auto"}
    path.write_text(json.dumps(record | {"expires_at": time.time() + 30 * 86400}))
    return path
