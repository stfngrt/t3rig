"""Work an issue board with T3 Code agents, one fresh thread per task."""

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from t3rig import __version__
from t3rig.boards import ADAPTERS, TrackerError
from t3rig.mcp import ACCESS_LEVELS, login
from t3rig.page import HOST, serve
from t3rig.paper import gather, publish
from t3rig.project import Project, load_project
from t3rig.scheduler import Scheduler, code_host, lead_file, poll, preview, state_file
from t3rig.state import save_state, single_runner
from t3rig.t3 import T3Error
from t3rig.threads import T3Code, TaskError
from t3rig.worktrees import origin


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="t3rig", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("check", "Validate tasks.yaml. Contacts nothing."),
        ("setup", "Create the board, its columns and the labels that are missing."),
        ("preview", "Show each card's workflow. Reads the board; changes nothing."),
        ("lead", "Make this T3 thread the lead: t3rig messages it when something needs it."),
        ("paper", "Write today's paper on the last 24 hours. Changes nothing on the board."),
        ("run", "Work Ready cards until Ctrl-C, with a live page of the board."),
    ):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument(
            "project",
            type=Path,
            nargs="?",
            default=Path("tasks.yaml"),
            help="path to the project's YAML file (default: tasks.yaml)",
        )
    command.add_argument("--once", action="store_true", help="poll once and exit, without the page")
    command.add_argument("--no-page", action="store_true", help="don't serve the page")
    command.add_argument(
        "--interval", type=int, default=30, help="seconds between polls (default: 30)"
    )
    command.add_argument(
        "--host",
        default=HOST,
        help="address to serve the page on; anyone who can reach it can read the page "
        "(default: 127.0.0.1)",
    )
    command.add_argument("--port", type=int, default=8765, help="the page's port (default: 8765)")
    text = "Sign in to T3. Tasks can't run above this access level."
    login_parser = commands.add_parser("login", help=text, description=text)
    login_parser.add_argument("--access", required=True, choices=ACCESS_LEVELS)
    return parser


def _login(access: str) -> None:
    info = login(access)
    expires = datetime.fromtimestamp(info["expires_at"], UTC).date()
    print(f"Signed in to {info['origin']} at {info['access']}, until {expires}.")
    print("Revoke it with `t3 auth session revoke` (find it with `t3 auth session list`).")


def wrong_origin(project: Project) -> str | None:
    """What's wrong if the checkout's `origin`, which cards are built from and pushed to, isn't the
    repository in `code`. Reads only the local git settings."""
    if not project.code:
        return None
    wanted, found = project.code.address, origin(project.cwd)
    host, _, repo = wanted.partition("/")
    if found and found.casefold() == f"{host.partition(':')[0]}/{repo}".casefold():
        return None
    return f"`code` is {wanted}, but this checkout's `origin` is {found or 'not a known address'}"


def _run(args: argparse.Namespace) -> None:
    if args.command == "login":
        _login(args.access)
        return
    project = load_project(args.project)
    board = ADAPTERS[project.tracker.kind](project.tracker)
    if args.command == "check":
        print(f"Valid project for {project.tracker.kind} {project.tracker.repo}")
        if warning := wrong_origin(project):
            print(f"warning: {warning}", file=sys.stderr)
    elif args.command == "setup":
        for line in board.setup(project.selectors) or ["nothing; it was all there"]:
            print(f"Created {line}")
    elif args.command == "preview":
        for line in preview(project, board) or ["No cards in the board's columns."]:
            print(line)
    elif args.command == "lead":
        thread = os.environ.get("T3CODE_THREAD_ID")
        if not thread:
            raise TaskError("run this inside the T3 thread that should lead")
        save_state(lead_file(state_file(project)), {"thread": thread})
        print(f"This thread now leads {project.tracker.repo}")
    elif args.command == "paper":
        t3, path = T3Code(), state_file(project)
        facts = gather(Scheduler(project, board, t3, path), datetime.now().astimezone())
        print(publish(project, t3, path, facts))
    else:
        if args.interval < 1:
            raise TaskError("interval must be positive")
        path = state_file(project)
        with single_runner(path):
            scheduler = Scheduler(project, board, T3Code(), path, code=code_host(project, board))
            if args.once:
                scheduler.tick()
            elif args.no_page:
                poll(scheduler, args.interval)
            else:
                serve(scheduler, args.interval, args.host, args.port)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        _run(args)
    except KeyboardInterrupt:
        return 0
    except (TaskError, T3Error, TrackerError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
