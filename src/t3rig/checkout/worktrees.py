"""The git side of a card's worktree: its branch, its worktree if there is one, and what a new one
starts from. T3 itself makes the worktree, or binds an existing one."""

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from t3rig.t3.threads import TaskError


def card_branch(card_id: str) -> str:
    """The branch a card is worked on: `issue-18`."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", card_id):
        raise TaskError(f"can't name a branch after card {card_id!r}")
    return f"issue-{card_id}"


def _git(cwd: Path, *args: str) -> str | None:
    """git's output, or None if it failed."""
    result = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False
    )
    return result.stdout.strip() if result.returncode == 0 else None


def find_worktree(cwd: Path, branch: str) -> Path | None:
    """The worktree that has `branch` checked out, in the repository holding `cwd`."""
    listing = _git(cwd, "worktree", "list", "--porcelain")
    if listing is None:
        raise TaskError(
            f"{cwd} isn't in a git repository, so tasks can't get worktrees; set `worktrees: false`"
        )
    path = None
    for line in listing.splitlines():
        if line.startswith("worktree "):
            path = line.removeprefix("worktree ")
        elif line == f"branch refs/heads/{branch}" and path:
            return Path(path)
    return None


def restore_worktree(cwd: Path, path: Path, branch: str) -> None:
    """Check the branch out again where its worktree was. What wasn't committed there is lost."""
    listed = find_worktree(cwd, branch)
    force = ["--force"] if listed and not listed.exists() else []  # git still lists a deleted one.
    if _git(cwd, "worktree", "add", *force, str(path), branch) is None:
        raise TaskError(f"worktree for {branch} was removed, and git can't make it again")


def task_folder(cwd: Path, worktree: Path) -> Path:
    """Where the project folder `cwd` is in a worktree of its repository: the same subfolder."""
    top = _git(cwd, "rev-parse", "--show-toplevel")
    return worktree / cwd.resolve().relative_to(Path(top).resolve()) if top else worktree


def new_worktree(cwd: Path, branch: str) -> dict[str, Any]:
    """T3's `workspaceStrategy` for a new worktree on `branch`. It starts from the remote's default
    branch, or the remote copy of the folder's current branch, or without a remote that branch."""
    current = _git(cwd, "branch", "--show-current")
    remote = _git(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    tracked = current and _git(cwd, "rev-parse", "--verify", f"refs/remotes/origin/{current}")
    if not remote and tracked:
        remote = f"origin/{current}"
    if remote:
        return {"type": "worktree", "branch": branch, "baseRef": remote, "startFromOrigin": True}
    if not current:
        raise TaskError(f"{cwd} has no branch checked out to start {branch} from")
    return {"type": "worktree", "branch": branch, "baseRef": current, "startFromOrigin": False}


def origin(cwd: Path) -> str | None:
    """The host and repository `origin` points to, such as `github.com/owner/app`, from an SSH or
    HTTPS address. Without a user, a token or a port, so it can be shown. None if there's none."""
    url = _git(cwd, "remote", "get-url", "origin") or ""
    match = re.fullmatch(r"\w+://(?:[^@/]*@)?([^:/]+)(?::\d+)?/(.+)", url) or re.fullmatch(
        r"(?:[^@/:]+@)?([^:/]+):(?!//)(.+)", url
    )
    if not match:
        return None
    return f"{match[1]}/{match[2].strip('/').removesuffix('.git')}"


def default_branch(cwd: Path) -> str | None:
    """The remote's default branch, such as `main`, as `origin/HEAD` names it."""
    remote = _git(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return remote.removeprefix("origin/") if remote else None


def uncommitted(folder: Path) -> bool:
    """Whether the folder has changes that aren't committed, untracked files included."""
    status = _git(folder, "status", "--porcelain")
    if status is None:
        raise TaskError(f"can't read git status in {folder}")
    return bool(status)


def committed(folder: Path) -> str | None:
    """The commit that has everything in the folder. None if something isn't committed."""
    return None if uncommitted(folder) else _git(folder, "rev-parse", "HEAD")


def changed_only(folder: Path, sha: str, paths: list[str]) -> bool:
    """Whether each file that differs between the commit `sha` and the worktree `folder` is one of
    these paths, or in one. They're relative to the worktree. False too if there's any doubt: work
    that isn't committed, a commit that's gone, a git error, or a path that's in neither of the two
    or isn't a plain one. Without paths, no file may differ."""
    named = [path.removesuffix("/").split("/") for path in paths]
    if any(part in {"", ".", ".."} for parts in named for part in parts):
        return False
    try:
        if uncommitted(folder):
            return False
        # With both names of a moved file, and whatever git's settings hide.
        options = ["--no-renames", "--no-relative", "--ignore-submodules=none", "--name-only", "-z"]
        command = ["git", "-C", str(folder), "diff", *options, sha, "--"]
        found = subprocess.run(command, capture_output=True, check=False)  # Names can be any bytes.
        for path in map("/".join, named):
            there = os.path.lexists(folder / path)
            if not there and _git(folder, "cat-file", "-e", f"{sha}:{path}") is None:
                return False
    except (TaskError, OSError, ValueError):
        return False
    files = [os.fsdecode(name).split("/") for name in found.stdout.split(b"\0") if name]
    return found.returncode == 0 and all(
        any(file[: len(parts)] == parts for parts in named) for file in files
    )


def ahead(folder: Path) -> int:
    """How many commits its branch has that the remote's default branch doesn't."""
    base = default_branch(folder)
    count = _git(folder, "rev-list", "--count", f"origin/{base}..HEAD") if base else None
    if count is None:
        raise TaskError(f"can't compare {folder} with the remote's default branch")
    return int(count)


def contains(folder: Path, sha: str) -> bool:
    """Whether the commit `sha` has everything committed in the folder."""
    return bool(sha) and _git(folder, "merge-base", "--is-ancestor", "HEAD", sha) is not None


def remove_worktree(cwd: Path, branch: str) -> bool:
    """Remove the branch's worktree, if it has one and nothing in it is uncommitted. git itself
    refuses a worktree with changes or untracked files. Says whether none is left."""
    worktree = find_worktree(cwd, branch)
    return worktree is None or _git(cwd, "worktree", "remove", str(worktree)) is not None
