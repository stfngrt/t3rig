import json
import os
import time
from copy import deepcopy
from functools import lru_cache, partial
from pathlib import Path

import pytest
import yaml
from anyio.from_thread import start_blocking_portal
from fastapi.testclient import TestClient
from jinja2 import BytecodeCache

from t3rig import folder, page, tasks_file

REPOSITORY = Path(__file__).parents[1]


class Compiled(BytecodeCache):
    """Every test makes a page server of its own, but its templates are compiled only once."""

    def __init__(self):
        self.kept = {}

    def load_bytecode(self, bucket):
        if bucket.key in self.kept:
            bucket.bytecode_from_string(self.kept[bucket.key])

    def dump_bytecode(self, bucket):
        self.kept[bucket.key] = bucket.bytecode_to_string()


@pytest.fixture(scope="session", autouse=True)
def quick_pages():
    """Requests share one event loop in a thread. Otherwise each would start its own."""
    with pytest.MonkeyPatch.context() as patch, start_blocking_portal() as portal:
        patch.setattr(page, "Environment", partial(page.Environment, bytecode_cache=Compiled()))
        patch.setattr(TestClient, "portal", portal)
        yield


@pytest.fixture(scope="session", autouse=True)
def quick_yaml():
    """Nearly every test reads the same few files, some at each poll. Each text is read once."""
    load, compose = lru_cache(None)(yaml.safe_load), lru_cache(None)(yaml.compose)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(yaml, "safe_load", lambda text: deepcopy(load(text)))
        patch.setattr(yaml, "compose", compose)  # Nobody changes what it returns.
        yield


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
def short_waits(monkeypatch):
    """How long a failed command waits for a stop signal that also reaches t3rig. A test that sends
    one waits as long as t3rig does."""
    monkeypatch.setattr("t3rig.scheduler.STOP_SECONDS", 0.01)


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
