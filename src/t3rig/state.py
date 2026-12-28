"""What t3rig keeps on this machine: running work, the history of finished steps, and a lock."""

import fcntl
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from t3rig.threads import TaskError


def load_state(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise TaskError(f"can't read state {path}: {error}") from error


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
        json.dump(state, handle, indent=2)
    os.replace(handle.name, path)


class History:
    """One JSON line per finished step, oldest first. Only ever appended to."""

    def __init__(self, path: Path):
        self.path = path

    def add(self, record: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a") as handle:
            handle.write(json.dumps(record) + "\n")

    def read(self) -> list[dict[str, Any]]:
        try:
            lines = self.path.read_text().splitlines()
        except FileNotFoundError:
            return []
        records: dict[Any, dict[str, Any]] = {}
        for index, line in enumerate(lines):
            try:
                record = json.loads(line)
            except ValueError:
                continue  # A crash mid-write leaves a partial line.
            # A crash before the state is saved records the same step again. A thread that its card
            # came back to has a record for each time.
            keys = ("thread", "started", "attempt", "round")
            records[tuple(map(record.get, keys)) if record.get("thread") else index] = record
        return list(records.values())


@contextmanager
def single_runner(path: Path) -> Iterator[None]:
    """Hold the project's lock, so one `t3rig run` works on it at a time."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Opened without truncating, so a refused process can't wipe the holder's record.
    with open(path.with_suffix(".lock"), "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            lock.seek(0)
            raise TaskError(
                f"t3rig is already running for this project ({lock.read() or 'unknown process'})"
            ) from error
        lock.seek(0)
        lock.truncate()
        lock.write(f"pid {os.getpid()}")
        lock.flush()
        yield
