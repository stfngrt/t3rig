"""Whether t3rig is paused. It's a file of its own, read each time before something starts, so the
page and the command line can write it while t3rig runs or not."""

import json
from datetime import UTC, datetime
from pathlib import Path

from t3rig.store.state import save_state

UNREADABLE = {"since": "", "by": ""}  # Counts as paused, so that damage never starts work.


def pause_file(state: Path) -> Path:
    return state.with_suffix(".pause.json")


def read_pause(state: Path) -> dict[str, str] | None:
    """Since when t3rig is paused, and where that came from: `by`, such as "by the lead". None if
    it isn't paused. Never fails."""
    try:
        found = json.loads(pause_file(state).read_text())
        since, by = found["since"], found["by"]
        if datetime.fromisoformat(since).tzinfo and by and isinstance(by, str):
            return {"since": since, "by": by}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return dict(UNREADABLE)


def pause(state: Path, by: str) -> bool:
    """Start nothing new from now on. False if t3rig was paused already, which stays as it was."""
    if read_pause(state) is not None:
        return False
    since = datetime.now(UTC).isoformat(timespec="seconds")
    save_state(pause_file(state), {"since": since, "by": by})
    return True


def resume(state: Path) -> bool:
    """Go on from the next poll. False if t3rig wasn't paused."""
    try:
        pause_file(state).unlink()
    except FileNotFoundError:
        return False
    return True


def when(since: str) -> str:
    """The time a pause began, on this machine's clock."""
    moment = datetime.fromisoformat(since).astimezone()
    return f"{moment.day} {moment:%B, %H:%M}"
