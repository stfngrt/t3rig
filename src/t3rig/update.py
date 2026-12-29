"""The helper that lets t3rig go live with a new version of itself.

t3rig can't restart the service it runs in and see what happens, so its go-live command starts this
helper in a systemd user unit of its own, which outlives that service. The helper restarts the
service and waits up to a minute for one successful poll by the new version. Without one, it stops
the service, brings back the previous version in the main folder with its tasks.yaml, starts that
and tells the lead. The change stays merged. The check command then says which it was, so t3rig
stops going live as for any other failure.

    go_live:
      run: uv run python -m t3rig.update start --service t3rig
      check: uv run python -m t3rig.update status

`python -m t3rig.update pull` only brings the main folder up to date, as going live does, for a
change that t3rig doesn't notice. It restarts nothing.

Everything this needs is imported here at the top: the helper replaces its own files while it runs.
"""

import argparse
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

from t3rig import folder, live
from t3rig.project import load_project
from t3rig.scheduler import state_file
from t3rig.state import load_state, save_state, state_folder
from t3rig.t3 import T3Cli, T3Error
from t3rig.threads import TaskError

WAIT_SECONDS = 60  # For the new version's first successful poll.
STATUS_SECONDS = 120  # How long `status` waits for the helper's decision.


def result_file(state: Path) -> Path:
    return state.with_suffix(".update.json")


def decide(
    restart: Callable[[], None],
    stop: Callable[[], None],
    polled_since: Callable[[datetime], bool],
    restore: Callable[[], None],
    tell: Callable[[str], None],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    wait: float = WAIT_SECONDS,
) -> str:
    """Restart, and keep the new version if it polls within `wait` seconds. Otherwise stop it, bring
    back the previous one, start that and tell the lead. Returns "kept", "restored", or "failed"
    if the previous one couldn't be brought back either."""
    problem = "couldn't be started"
    if worked(restart):
        problem = "didn't poll within a minute of going live"
        started = clock()  # Once the old process is gone, so its polls don't count.
        while (clock() - started).total_seconds() < wait:
            if polled_since(started):
                return "kept"
            sleep(1)
        if polled_since(started):
            return "kept"
    worked(stop)  # It could still change files, or systemd could start it again meanwhile.
    back = worked(restore) and worked(restart)
    tell(
        f"t3rig: its new version {problem}, "
        + (
            "so the previous one runs again. "
            if back
            else "and the previous one couldn't be brought back: t3rig may not be running. "
        )
        + "The change stays merged, and going live has stopped."
    )
    return "restored" if back else "failed"


def worked(action: Callable[[], None]) -> bool:
    """Run a command, and say whether it worked."""
    try:
        action()
        return True
    except (OSError, TaskError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return False


def polled(state: Path) -> Callable[[datetime], bool]:
    def since(moment: datetime) -> bool:
        try:
            at = load_state(state.with_suffix(".poll.json")).get("at")
        except TaskError:
            return False
        return bool(at) and datetime.fromisoformat(at) >= moment

    return since


def systemctl(verb: str, service: str) -> Callable[[], None]:
    def ask() -> None:
        subprocess.run(["systemctl", "--user", verb, service], check=True)

    return ask


def tell_lead(state: Path) -> Callable[[str], None]:
    def tell(text: str) -> None:
        try:
            lead = load_state(state.with_suffix(".lead.json")).get("thread")
            if lead:
                T3Cli().send(lead, text)
        except (T3Error, TaskError) as error:
            print(f"Couldn't tell the lead: {error}", file=sys.stderr)

    return tell


def from_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise TaskError(f"{name} isn't set: run this as t3rig's go_live command")
    return value


def start(service: str) -> None:
    """Start the helper in a unit of its own, and return at once."""
    card, before, after = (from_env(f"T3RIG_{x}") for x in ("CARD", "BEFORE", "AFTER"))
    state = Path(from_env("T3RIG_STATE"))
    if not os.environ.get("T3RIG_TASKS"):  # An older t3rig goes live, which can't undo this one's.
        path = Path.cwd() / "tasks.yaml"
        if state_file(load_project(path)) != state:
            raise TaskError(
                f"{path} isn't the file that t3rig runs with, so it couldn't be brought back. "
                f"Restart {service} by hand"
            )
        folder.note_older(Path.cwd(), state, before, after)
    result_file(state).unlink(missing_ok=True)
    subprocess.run(
        [
            "systemd-run",
            "--user",
            "--collect",
            f"--unit=t3rig-update-{card}-{after[:8]}",
            "--same-dir",
            f"--setenv=PATH={os.environ.get('PATH', '')}",  # For git and t3.
            sys.executable,
            "-m",
            "t3rig.update",
            "run",
            f"--service={service}",
            f"--card={card}",
            f"--before={before}",
            f"--after={after}",
            f"--state={state}",
            f"--main={Path.cwd()}",
        ],
        check=True,
    )


def run(args: argparse.Namespace) -> None:
    state, main = Path(args.state), Path(args.main)
    notes: list[str] = []
    outcome = decide(
        systemctl("restart", args.service),
        systemctl("stop", args.service),
        polled(state),
        lambda: notes.extend(folder.restore(main, state, args.before)),
        lambda text: tell_lead(state)(" ".join([text, *notes])),
        wait=args.wait,
    )
    save_state(result_file(state), {"card": args.card, "after": args.after, "result": outcome})


def status(state: Path, card: str, after: str, sleep: Callable[[float], None] = time.sleep) -> bool:
    """Wait for the helper's decision on this card's version. True if it was kept."""
    for _ in range(STATUS_SECONDS):
        result = load_state(result_file(state))
        if result.get("card") == card and result.get("after") == after:
            return result.get("result") == "kept"
        sleep(1)
    return False


def pull(path: Path) -> None:
    """Bring the main folder up to date, with the changes in its tasks.yaml. Restarts nothing."""
    folder.finish_all(path, state_folder())
    project = load_project(path)
    main, state = project.cwd, state_file(project)
    before = first = folder.head(main)
    for run in load_state(state).get("runs", {}).values():
        if (going := run.get("live")) and going["phase"] != "queued":
            if run["state"] != "blocked":
                raise TaskError("a card is going live just now; try again once that's done")
            before = going.get("before", before)  # What it goes back to if it's tried again.
    problem, notes = live.unready(main, project.source), []
    if not problem:
        problem, notes = live.update(main, Event(), project.source, state, before)
    if problem:
        raise TaskError(f"the main folder {main} couldn't be brought up to date: {problem}")
    now = folder.head(main)
    print(f"{main} is at {now[:7]}" + (", as before." if now == first else f", from {first[:7]}."))
    if now != first:
        print("\n".join(notes) or "Nothing in tasks.yaml needed a decision.")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m t3rig.update", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("start").add_argument("--service", required=True)
    commands.add_parser("status")
    text = "Bring the main folder up to date, and keep the settings changed on the page."
    puller = commands.add_parser("pull", help=text, description=text)
    puller.add_argument("project", type=Path, nargs="?", default=Path("tasks.yaml"))
    helper = commands.add_parser("run")
    for name in ("service", "card", "before", "after", "state", "main"):
        helper.add_argument(f"--{name}", required=True)
    helper.add_argument("--wait", type=float, default=WAIT_SECONDS)
    args = parser.parse_args(argv)
    try:
        if args.command == "start":
            start(args.service)
        elif args.command == "run":
            run(args)
        elif args.command == "pull":
            pull(args.project)
        else:
            state = Path(from_env("T3RIG_STATE"))
            kept = status(state, from_env("T3RIG_CARD"), from_env("T3RIG_AFTER"))
            print("The new version runs." if kept else "The new version wasn't kept.")
            return 0 if kept else 1
    except (TaskError, OSError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
