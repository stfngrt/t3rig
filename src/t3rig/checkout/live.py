"""Going live: after a merge, bring the project's main folder up to date and run the project's
command there, under the operator's account and without a sandbox. t3rig never overwrites or sets
aside anything in that folder, except for the settings in tasks.yaml: see folder.py."""

import os
import re
import signal
import subprocess
import time
from contextlib import suppress
from pathlib import Path
from threading import Event
from typing import Any

from t3rig.checkout import folder
from t3rig.checkout.worktrees import _git, default_branch
from t3rig.t3.threads import TaskError

TIMEOUT_SECONDS = 30 * 60
FETCH_SECONDS = 60  # As for the other programs t3rig runs that use the network.
END_SECONDS = 3  # Between asking a command to stop and killing it.
OUTPUT = 3000  # Characters of a command's output that go on the card.


def unready(main: Path, tasks: Path | None) -> str | None:
    """Why the main folder can't be brought up to date, or None. Its tasks.yaml may have changes."""
    branch = default_branch(main)
    if not branch:
        return "it has no remote default branch (origin/HEAD)"
    if _git(main, "branch", "--show-current") != branch:
        return f"it isn't on the default branch, {branch}"
    changed = folder.dirty(main, tasks)
    if changed is None:
        return "git can't read it"
    if changed:
        return "it has changes that aren't committed"
    return None


class Stopped(Exception):
    """A command was stopped before it ended. Its text says why."""


def update(
    main: Path, stopping: Event, tasks: Path | None, state: Path, before: str
) -> tuple[str | None, list[str]]:
    """Fetch, and fast-forward the main folder to the remote's default branch, with the changes in
    its tasks.yaml. Says why that didn't work, or None, and what the lead should know. git's own
    words stay out: they can hold an address."""
    try:
        fetch = ["git", "-C", str(main), "fetch", "--quiet", "origin"]
        code, _ = finish(fetch, stopping, FETCH_SECONDS)
    except Stopped as stopped:
        return f"`git fetch` was stopped {stopped}", []
    if code != 0:
        return "`git fetch` failed", []
    target = _git(main, "rev-parse", f"origin/{default_branch(main)}") or ""
    try:
        return folder.merge(main, tasks, state, target, before)
    except TaskError as error:
        return str(error), []


def run(command: str, main: Path, env: dict[str, str], stopping: Event) -> tuple[bool, str]:
    """Run a go-live command. Says whether it exited with 0, with the end of its output. Once
    t3rig is being stopped, the command is stopped too, which counts as not having worked."""
    if stopping.is_set():
        return False, "t3rig is being stopped."
    try:
        code, output = finish(
            command, stopping, TIMEOUT_SECONDS, shell=True, cwd=main, env={**os.environ, **env}
        )
    except Stopped as stopped:
        return False, f"It was stopped {stopped}."
    if len(output) > OUTPUT:
        output = "…" + output[-OUTPUT:]
    return code == 0, f"Exit status {code}.\n\n{fenced(output)}"


def finish(
    command: str | list[str], stopping: Event, seconds: float, **options: Any
) -> tuple[int, str]:
    """Run a command to its end, and return its exit status and output. After this many seconds,
    or once t3rig is being stopped, the command and all it started are stopped instead."""
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        process_group=0,  # To stop what it started as well.
        **options,
    )
    deadline = time.monotonic() + seconds
    try:
        while True:
            try:
                out, err = process.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if stopping.is_set():
                    end(process)
                    raise Stopped("because t3rig is being stopped") from None
                if time.monotonic() > deadline:
                    end(process)
                    span = f"{seconds} seconds" if seconds < 120 else f"{seconds // 60} minutes"
                    raise Stopped(f"after {span}") from None
    except BaseException:  # Ctrl-C without the page.
        end(process)
        raise
    return process.returncode, (out + err).strip()


def end(process: subprocess.Popen) -> None:
    """Stop a command and what it started: ask first, and kill what's left after a few seconds."""
    for sent in (signal.SIGTERM, signal.SIGKILL):
        with suppress(ProcessLookupError):
            os.killpg(process.pid, sent)
        with suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=END_SECONDS)
            return


def fenced(text: str) -> str:
    """The text as a code block that nothing in it can end early."""
    longest = max((len(x) for x in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text or '(no output)'}\n{fence}"
