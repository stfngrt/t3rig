"""Run board tasks or OpenRig seats as T3 Code threads."""

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from t3rig import __version__
from t3rig.mcp import ACCESS_LEVELS, login
from t3rig.rig import (
    RigError,
    ago,
    down,
    log,
    seat_rows,
    select_seats,
    send,
    start_task,
    stop,
    up,
)
from t3rig.skills import apply_skills, plan_skills
from t3rig.spec import Rig, SpecError, load_rig
from t3rig.t3 import T3Cli, T3Error
from t3rig.task_spec import load_project
from t3rig.tasks import preview, schedule
from t3rig.threads import T3, T3Code
from t3rig.tracker import TrackerError
from t3rig.watch import dispatchers, last_check, watch, watch_holder, watch_running


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="t3rig", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    tasks = commands.add_parser("tasks", help="Run board workflows with fresh T3 threads.")
    tasks.add_argument("project", type=Path, help="path to a task project YAML file")
    action = tasks.add_mutually_exclusive_group()
    action.add_argument(
        "--check", action="store_true", help="validate locally without starting work"
    )
    action.add_argument(
        "--preview", action="store_true", help="read the board without writing or starting tasks"
    )
    action.add_argument("--once", action="store_true", help="run one scheduler poll")
    tasks.add_argument("--interval", type=int, default=30, help="seconds between polls")

    validate_parser = commands.add_parser("validate", help="Check that t3rig can run a rig spec.")
    validate_parser.add_argument("rig", help="path to rig.yaml")

    up_parser = commands.add_parser(
        "up", help="Install the rig's skills and start a T3 thread for each seat without one."
    )
    up_parser.add_argument("rig", help="path to rig.yaml")
    up_parser.add_argument(
        "--yes", action="store_true", help="apply the skill changes shown, then start the seats"
    )

    login_parser = commands.add_parser(
        "login",
        help="Sign in to T3's /mcp, for runtime modes, effort and down. "
        "Seats can't be launched above this level.",
    )
    login_parser.add_argument("--access", required=True, choices=ACCESS_LEVELS)

    down_parser = commands.add_parser(
        "down", help="Interrupt and archive seats' threads, keeping their transcripts."
    )
    down_parser.add_argument("rig", help="path to rig.yaml")
    down_parser.add_argument("--seat", help="only this seat, as pod.member")
    down_parser.add_argument(
        "--task",
        metavar="TASK",
        help='only this issue\'s task threads, every round, such as "#18"',
    )

    stop_parser = commands.add_parser(
        "stop", help="Interrupt a seat's current run, keeping its thread so it can be messaged."
    )
    stop_parser.add_argument("rig", help="path to rig.yaml")
    stop_parser.add_argument("seat", help="seat as pod.member")
    stop_parser.add_argument("--task", metavar="TASK", help="a per-task seat's task thread")

    ps_parser = commands.add_parser("ps", help="Show each seat's T3 thread and status.")
    ps_parser.add_argument("rig", help="path to rig.yaml")
    ps_parser.add_argument("--json", action="store_true", help="print JSON")

    send_parser = commands.add_parser("send", help="Message seats through their T3 threads.")
    send_parser.add_argument("rig", help="path to rig.yaml")
    send_parser.add_argument(
        "args",
        nargs="+",
        metavar="[seat] message",
        help="seat as pod.member, then the message or - to read it from stdin; "
        "leave out the seat with --pod or --all",
    )
    target = send_parser.add_mutually_exclusive_group()
    target.add_argument("--pod", help="send to every seat in this pod")
    target.add_argument("--all", action="store_true", help="send to every seat in the rig")
    send_parser.add_argument("--from", dest="sender", metavar="SEAT", help="the sending seat")
    send_parser.add_argument("--raw", action="store_true", help="leave out the From/To header")
    send_parser.add_argument("--wait", action="store_true", help="wait for the seat's reply")
    send_parser.add_argument(
        "--task",
        metavar="TASK",
        help='a per-task seat\'s task thread, such as "#18" or "#18 r2"; without it, its only one',
    )
    send_parser.add_argument(
        "--new",
        action="store_true",
        help="start the per-task seat's thread for --task first, with its brief",
    )

    log_parser = commands.add_parser("log", help="Show a seat's latest messages.")
    log_parser.add_argument("rig", help="path to rig.yaml")
    log_parser.add_argument("seat", help="seat as pod.member")
    log_parser.add_argument("--task", metavar="TASK", help="a per-task seat's task thread")
    log_parser.add_argument(
        "--messages", type=int, default=10, help="how many messages to show (default: 10)"
    )
    log_parser.add_argument(
        "--thread",
        metavar="ID",
        help="an earlier thread of this seat, such as one `down` archived, by its T3 thread id",
    )

    watch_parser = commands.add_parser(
        "watch",
        help="Ping each dispatcher when a seat it delegates to finishes or needs input, "
        "and a seat when an issue is queued or answered.",
    )
    watch_parser.add_argument("rig", help="path to rig.yaml")
    watch_parser.add_argument(
        "--interval", type=float, default=15, help="seconds between seat checks (default: 15)"
    )
    watch_parser.add_argument(
        "--tracker-interval",
        type=float,
        default=60,
        help="seconds between issue tracker checks, if rig.t3rig.yaml sets one (default: 60)",
    )
    watch_parser.add_argument("--once", action="store_true", help="check once and exit")

    run_parser = commands.add_parser(
        "run",
        help="Bring the rig up as `up` does, then serve it as `serve` does, in the foreground. "
        "Ctrl-C stops serving and leaves the seats running. Needs the serve extra: "
        "uv sync --extra serve.",
    )
    run_parser.add_argument("rig", help="path to rig.yaml")
    run_parser.add_argument(
        "--yes", action="store_true", help="apply the skill changes shown, as `up --yes` does"
    )
    serve_parser = commands.add_parser(
        "serve",
        help="Run watch as a server, with a live read-only status page on 127.0.0.1, or --host. "
        "Needs the serve extra: uv sync --extra serve.",
    )
    serve_parser.add_argument("rig", help="path to rig.yaml")
    for server_parser in (run_parser, serve_parser):
        server_parser.add_argument(
            "--host",
            default="127.0.0.1",
            help="address to serve on, such as a LAN address; anyone who can reach it can read "
            "the page (default: 127.0.0.1)",
        )
        server_parser.add_argument("--port", type=int, default=8765, help="port (default: 8765)")
        server_parser.add_argument(
            "--interval", type=float, default=15, help="seconds between seat checks (default: 15)"
        )
        server_parser.add_argument(
            "--tracker-interval",
            type=float,
            default=60,
            help="seconds between issue tracker checks, if rig.t3rig.yaml sets one (default: 60)",
        )
    return parser


def _validate(rig: Rig) -> None:
    print(f"{rig.name}: OK ({len(rig.seats)} seats, {len(rig.edges)} edges)")


def _up(rig: Rig, t3: T3, yes: bool) -> int:
    plan = plan_skills(rig)  # Before anything starts, so a refusal leaves nothing half done.
    for problem in plan.errors:
        print(f"error: {problem}", file=sys.stderr)
    if plan.errors:
        return 1
    if plan.has_changes:
        for line in plan.lines():
            print(line)
        if not yes:
            print(
                "No changes made. Re-run with --yes to apply the skill changes and start the seats."
            )
            return 1
        apply_skills(plan)
    else:
        for line in plan.note_lines():
            print(line)
        apply_skills(plan)  # Only re-records files that already match; the project isn't touched.
    for line in up(rig, t3):
        print(line)
    return 0


def _status_text(row: dict) -> str:
    pending = row["pending_requests"]
    return f"needs input ({pending})" if pending else row["status"]


def _ps(rig: Rig, t3: T3, as_json: bool) -> None:
    rows = seat_rows(rig, t3)
    checked, running, holder = last_check(rig), watch_running(rig), watch_holder(rig)
    if as_json:
        status = {
            "seats": rows,
            "watch_running": running,
            "watch_holder": holder,
            "watch_last_check": checked,
        }
        print(json.dumps(status, indent=2))
        return
    table = [("SEAT", "RUNTIME", "MODEL", "MODE", "STATUS", "UPDATED", "THREAD")]
    for row in rows:
        table.append(
            (
                f"{row['seat']} {row['task']}" if row["task"] else row["seat"],
                row["runtime"],
                row["model"] or "-",
                row["mode"] or "-",
                _status_text(row),
                ago(row["updated_at"]),
                row["link"] or "-",
            )
        )
    widths = [max(len(line[i]) for line in table) for i in range(len(table[0]))]
    for line in table:
        print(
            "  ".join(cell.ljust(width) for cell, width in zip(line, widths, strict=True)).rstrip()
        )
    for row in rows:
        if row["extra_threads"]:
            print(
                f"warning: {row['seat']} has {row['extra_threads']} older thread(s) titled "
                f"{row['title']}; using the newest",
                file=sys.stderr,
            )
    if dispatchers(rig) or rig.tracker:
        state = "not running" if not running else f"running in {holder}" if holder else "running"
        print(f"watch: {state}, " + (f"last check {ago(checked)}" if checked else "has never run"))


def _send(rig: Rig, t3: T3, args: argparse.Namespace) -> int:
    fan_out = args.pod is not None or args.all
    expected = 1 if fan_out else 2
    if len(args.args) != expected:
        usage = "a message" if fan_out else "a seat and a message"
        raise RigError(f"send needs {usage}")
    if fan_out and args.wait:
        raise RigError("--wait only works with one seat")
    if fan_out and (args.task or args.new):
        raise RigError("--task and --new only work with one seat")
    if args.new and not args.task:
        raise RigError('--new needs --task, such as --task "#18"')
    seat = None if fan_out else args.args[0]
    seats = select_seats(rig, seat, args.pod, args.all, args.sender)
    text = args.args[-1]
    message = sys.stdin.read() if text == "-" else text
    if args.new:
        print(start_task(rig, t3, seats[0], args.task))
    results = send(rig, t3, seats, message, args.sender, args.raw, args.wait, args.task)
    for result in results:
        if result.error:
            print(f"error: {result.seat.seat_id}: {result.error}", file=sys.stderr)
        elif fan_out:
            print(f"{result.seat.seat_id}: {result.output.strip()}")
        else:
            print(result.output, end="")
    return 1 if any(result.error for result in results) else 0


def _login(access: str) -> None:
    info = login(access)
    expires = datetime.fromtimestamp(info["expires_at"], UTC).date()
    print(f"Signed in to {info['origin']} at {info['access']}, until {expires}.")
    print("Revoke it with `t3 auth session revoke` (find it with `t3 auth session list`).")


def _down(rig: Rig, t3: T3, seat: str | None, task: str | None) -> int:
    lines, ok = down(rig, t3, seat, task)
    for line in lines:
        print(line)
    return 0 if ok else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    # argparse can't take `send`'s message after options, as in `send rig seat --task "#18" msg`.
    if extra and args.command == "send" and not any(e.startswith("-") and e != "-" for e in extra):
        args.args += extra
    elif extra:
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    t3 = T3Code(T3Cli())
    try:
        if args.command == "login":
            _login(args.access)
            return 0
        if args.command == "tasks":
            project = load_project(args.project)
            if args.interval < 1:
                raise RigError("interval must be positive")
            if args.check:
                print(f"Valid task project for {project.tracker.kind} {project.tracker.repo}")
            elif args.preview:
                preview(project)
            else:
                schedule(project, t3, args.once, args.interval)
            return 0
        rig = load_rig(args.rig)
        if args.command == "validate":
            _validate(rig)
        elif args.command == "up":
            return _up(rig, t3, args.yes)
        elif args.command == "down":
            return _down(rig, t3, args.seat, args.task)
        elif args.command == "stop":
            print(stop(rig, t3, args.seat, task=args.task))
        elif args.command == "ps":
            _ps(rig, t3, args.json)
        elif args.command == "send":
            return _send(rig, t3, args)
        elif args.command == "log":
            print(log(rig, t3, args.seat, args.messages, args.thread, args.task), end="")
        elif args.command in ("serve", "run"):
            try:
                from t3rig.serve import serve
            except ModuleNotFoundError as error:
                raise RigError(
                    f"{args.command} needs the serve extra ({error.name} is missing): "
                    "run `uv sync --extra serve` in the t3rig checkout"
                ) from error
            up_first = (lambda: _up(rig, t3, args.yes)) if args.command == "run" else None
            return serve(
                rig, t3, args.port, args.interval, args.tracker_interval, args.host, up_first
            )
        elif args.command == "watch":
            watch(
                rig,
                t3,
                args.interval,
                once=args.once,
                out=lambda line: print(line, flush=True),
                tracker_interval=args.tracker_interval,
            )
    except KeyboardInterrupt:
        return 0
    except SpecError as error:
        for problem in error.errors:
            print(f"error: {problem}", file=sys.stderr)
        return 1
    except (RigError, T3Error, TrackerError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
