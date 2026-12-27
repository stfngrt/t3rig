"""Going live: after a merge, bring the project's main folder up to date and run the project's
command there, under the operator's account and without a sandbox. t3rig never overwrites or sets
aside anything in that folder."""

import os
import re
import signal
import subprocess
import time
from contextlib import suppress
from pathlib import Path
from threading import Event

from t3rig.worktrees import _git, default_branch

TIMEOUT_SECONDS = 30 * 60
END_SECONDS = 3  # Between asking a command to stop and killing it.
OUTPUT = 3000  # Characters of a command's output that go on the card.


def unready(main: Path) -> str | None:
    """Why the main folder can't be brought up to date, or None."""
    branch = default_branch(main)
    if not branch:
        return "it has no remote default branch (origin/HEAD)"
    if _git(main, "branch", "--show-current") != branch:
        return f"it isn't on the default branch, {branch}"
    status = _git(main, "status", "--porcelain")
    if status is None:
        return "git can't read it"
    if status:
        return "it has changes that aren't committed"
    return None


def head(main: Path) -> str:
    return _git(main, "rev-parse", "HEAD") or ""


def update(main: Path) -> bool:
    """Fetch, and fast-forward the main folder to the remote's default branch. Nothing else."""
    branch = default_branch(main)
    return (
        _git(main, "fetch", "--quiet", "origin") is not None
        and _git(main, "merge", "--ff-only", "--quiet", f"origin/{branch}") is not None
    )


def run(command: str, main: Path, env: dict[str, str], stopping: Event) -> tuple[bool, str]:
    """Run a go-live command. Says whether it exited with 0, with the end of its output. Once
    t3rig is being stopped, the command is stopped too, which counts as not having worked."""
    if stopping.is_set():
        return False, "t3rig is being stopped."
    process = subprocess.Popen(
        command,
        shell=True,
        cwd=main,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        env={**os.environ, **env},
        process_group=0,  # To stop what it started as well.
    )
    deadline = time.monotonic() + TIMEOUT_SECONDS
    try:
        while True:
            try:
                out, err = process.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if stopping.is_set():
                    end(process)
                    return False, "t3rig is being stopped."
                if time.monotonic() > deadline:
                    end(process)
                    return False, f"Stopped after {TIMEOUT_SECONDS // 60} minutes."
    except BaseException:  # Ctrl-C without the page.
        end(process)
        raise
    output = (out + err).strip()
    if len(output) > OUTPUT:
        output = "…" + output[-OUTPUT:]
    return process.returncode == 0, f"Exit status {process.returncode}.\n\n{fenced(output)}"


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
