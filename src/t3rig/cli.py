"""Work an issue board with T3 Code agents, one thread for each step of a card."""

import argparse
import os
import select
import sys
from collections.abc import Sequence
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from shutil import which
from threading import Thread
from typing import Any

from t3rig import __version__
from t3rig.checkout.folder import finish_all
from t3rig.checkout.worktrees import origin
from t3rig.config.project import Project, load_project
from t3rig.pages import decisions
from t3rig.pages.devices import new_code
from t3rig.pages.guard import HOST
from t3rig.pages.merges import look_up
from t3rig.pages.paper import gather, publish
from t3rig.services import CODE_HOSTS, TRACKERS, repo_address
from t3rig.services.boards import Board, Missing, TrackerError, card_ref
from t3rig.store import decisions as kept_decisions
from t3rig.store.finished import fill, former, keep_filling, look
from t3rig.store.state import load_state, running, save_state, single_runner, state_folder
from t3rig.t3.mcp import ACCESS_LEVELS, login
from t3rig.t3.t3 import T3Error
from t3rig.t3.threads import T3Code, TaskError
from t3rig.work import questions
from t3rig.work.pause import pause, read_pause, resume, when
from t3rig.work.prompts import unmarked
from t3rig.work.scheduler import Scheduler, code_host, lead_file, poll, preview, state_file

BESIDE_SECONDS = 0.5  # For a text on stdin that a command doesn't take.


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
        ("pause", "Start nothing new, also after a restart. Agents that work finish their step."),
        ("resume", "Go on after a pause, from the same point."),
        ("pair", "Show a code that lets another device on the network use t3rig's pages."),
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
        help="address of this computer to serve the page on too, for devices paired with "
        "`t3rig pair` (default: only 127.0.0.1)",
    )
    command.add_argument("--port", type=int, default=8765, help="the page's port (default: 8765)")
    asking = {
        "questions": "Show the open questions, with whom each is, and the answers so far.",
        "ask": "Put questions of the lead's own to the operator, on t3rig's pages. They come from "
        "stdin, in the form that agents use. Only the lead's T3 thread can do this.",
        "withdraw": "Take back a question that the lead asked with `t3rig ask`. Only the lead's T3 "
        "thread can do this.",
        "answer": "Answer an agent's question as the lead, with the text from stdin. It always "
        "counts as the lead's answer, whoever runs this.",
        "pass-on": "Give an agent's question to the operator, with a note from stdin if there's "
        "something to add.",
        "decisions": "Show what the operator decided and what the lead answered for them, the "
        "newest first.",
        "decide": "Write down what the operator decided in T3. Only the lead's T3 thread can do "
        "this.",
    }
    for name, text in asking.items():
        command = commands.add_parser(name, help=text, description=text)
        about = "the card's number, such as 12"
        if name == "questions":
            which = command.add_mutually_exclusive_group()
            which.add_argument("card", help=about, nargs="?")
            text = "show the whole round that this question is in, open or not"
            which.add_argument("--id", type=int, help=text)
        elif name == "decisions":
            text = "words that each one has, or one's number, such as D12, for all of it"
            command.add_argument("words", nargs="*", help=text)
            command.add_argument("--card", help=f"only those about this card: {about}")
        elif name == "decide":
            command.add_argument("what", help="what was decided, in one sentence")
            command.add_argument("--said", required=True, help="the operator's own words")
            command.add_argument("--because", default="", help="why, if they said so")
            command.add_argument("--card", help=f"what it's about: {about}")
            command.add_argument("--thread", help="the link to the thread where they said it")
            text = "the id of the question that this answers, if that was done in T3 or in a "
            text += "comment: `t3rig decisions` shows it"
            command.add_argument("--question", type=int, help=text)
            text = "the number of the decision that this one replaces, such as D12"
            command.add_argument("--replaces", help=text)
        elif name == "ask":
            command.add_argument("--card", help=f"what they're about: {about}")
        elif name == "withdraw":
            command.add_argument("id", type=int, help="the question's id, as `t3rig ask` gave it")
        else:
            command.add_argument("card", help=about)
            command.add_argument("question", type=int, help="the question's number")
        if name == "answer":
            command.add_argument(
                "--because",
                required=True,
                help="how you know: the place in the code or docs, or where the operator said it",
            )
            command.add_argument(
                "--said", default="", help="the operator's own words, for a question marked theirs"
            )
            command.add_argument(
                "--accept", action="store_true", help="take the recommendation, without stdin"
            )
        if name == "pass-on":
            command.add_argument("--recommend", default="", help="your answer, if it's another one")
            command.add_argument(
                "--choice",
                action="append",
                default=[],
                help="what the operator can pick, with what it means after a colon; two to four "
                "times, in place of the agent's choices",
            )
        command.add_argument(
            "--project",
            type=Path,
            default=Path("tasks.yaml"),
            help="path to the project's YAML file (default: tasks.yaml)",
        )
    text = "Sign in to T3. Tasks can't run above this access level."
    login_parser = commands.add_parser("login", help=text, description=text)
    login_parser.add_argument("--access", required=True, choices=ACCESS_LEVELS)
    return parser


def _login(access: str) -> None:
    info = login(access)
    expires = datetime.fromtimestamp(info["expires_at"]).date()  # In this computer's time zone.
    print(f"Signed in to {info['origin']} at {info['access']}, until {expires}.")
    print("Revoke it with `t3 auth session revoke` (find it with `t3 auth session list`).")


def wrong_origin(project: Project) -> str | None:
    """What's wrong if the checkout's `origin`, which cards are built from and pushed to, isn't the
    repository in `code`. Reads only the local git settings."""
    if not project.code:
        return None
    wanted, found = repo_address(project.code), origin(project.cwd)
    host, _, repo = wanted.partition("/")
    if found and found.casefold() == f"{host.partition(':')[0]}/{repo}".casefold():
        return None
    return f"`code` is {wanted}, but this checkout's `origin` is {found or 'not a known address'}"


def missing_programs(project: Project) -> list[str]:
    """What to do for each service in use whose program isn't on the PATH. Contacts nothing."""
    logins: dict[tuple[str, str], dict[str, str]] = {}  # By service, then by address.
    for services, config in ((TRACKERS, project.tracker), (CODE_HOSTS, project.code_host)):
        service = services[config.kind] if config else None
        if service and service.program and not which(service.program):
            found = logins.setdefault((service.name, service.program), {})
            found.setdefault(config.host or service.host, f"`{service.sign_in(config.host)}`")
    return [
        f"{name} needs `{program}`, which isn't installed. "
        f"Then sign in with {' and '.join(found.values())}"
        for (name, program), found in logins.items()
    ]


def origin_of_pause(state: Path) -> str:
    """Where this command runs, for the pages to say who paused."""
    thread = os.environ.get("T3CODE_THREAD_ID")
    if not thread:
        return "from the command line"
    with suppress(TaskError):  # Not knowing who leads is no reason not to pause.
        if load_state(lead_file(state)).get("thread") == thread:
            return "by the lead"
    return "by another T3 thread"


def _pause(project: Project) -> None:
    path, repo = state_file(project), project.tracker.repo
    new, paused = pause(path, origin_of_pause(path)), read_pause(path)
    if new:
        print(f"Paused {repo}. Agents that are working finish their step, and nothing new starts.")
    elif paused and paused["since"]:
        print(f"{repo} is already paused, since {when(paused['since'])}, {paused['by']}.")
    else:
        print(f"{repo} is already paused: its pause file can't be read. `t3rig resume` clears it.")


def _pair(project: Project) -> None:
    path = state_file(project)
    # Not at the top: only two commands need it, and it loads slowly.
    from t3rig.pages.serving import page_file

    process, about = running(path), load_state(page_file(path))
    if process is None:
        raise TaskError("t3rig isn't running for this project; start it with `t3rig run --host`")
    if about.get("pid") != process:
        raise TaskError(
            "t3rig runs without a network address, so no other device can reach it; start it with "
            "`t3rig run --host` and this computer's address, such as 192.0.2.10"
        )
    print(f"On the device, open {about['address']} and enter this code:\n\n  {new_code(path)}\n")
    print("It works once, for 10 minutes. An older code has ended.")
    if not about["there"]:
        print(
            "That address isn't there yet. t3rig keeps trying: its output says why and when it is."
        )


def _typed() -> str:
    """What's on stdin. Nothing if that's a terminal, where nobody knows that t3rig waits."""
    return "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()


def typed_beside() -> str:
    """The start of a text on stdin for a command that takes none, or "". It never waits for long:
    stdin can stay open with nothing on it."""
    if sys.stdin is None or sys.stdin.isatty():
        return ""
    try:
        stdin = sys.stdin.fileno()
    except OSError:  # Not a real file, as in the tests.
        return sys.stdin.read().strip()
    while select.select([stdin], [], [], BESIDE_SECONDS)[0]:
        found = os.read(stdin, 65_536)
        if not found or found.strip():
            return found.decode(errors="replace").strip()
    return ""


def _leads(path: Path) -> str:
    """The thread this runs in, if it's the lead's. That prevents mistakes, such as a builder that
    asks for its own merge. It doesn't stop an agent that pretends to be the lead."""
    lead = load_state(lead_file(path)).get("thread")
    if not lead:
        raise TaskError("this project has no lead; `t3rig lead` makes a T3 thread the lead")
    if os.environ.get("T3CODE_THREAD_ID") != lead:
        raise TaskError("only the project's lead can do this, in its own T3 thread")
    return lead


def _title(path: Path, board: Board, card_id: str) -> str:
    """The title of a card, also a closed one's. An error if there's no such card."""
    with suppress(Missing):
        before = former(path, card_id)
        title = before["title"] if before else board.card(card_id).title
        if title is not None:
            return title
    raise TaskError(f"there's no card {card_ref(card_id)}")


def _ask(args: argparse.Namespace, path: Path, board: Board) -> None:
    thread, card = _leads(path), None
    asked = questions.read_own(unmarked(_typed()))
    if args.card:
        card_id = args.card.removeprefix("#")
        card = next((card for card in board.cards() if card.id == card_id), None)
        if card is None:
            _title(path, board, card_id)
            raise TaskError(f"card {card_ref(card_id)} is closed")
        if card.state == "done":
            raise TaskError(f"card {card.ref} is done")
    about = {"card": card.id if card else "", "card_title": card.title if card else ""}
    about |= {"card_url": card.url if card else "", "thread": thread}
    placed = card is not None and bool(card.state or card.conflict)
    for row in questions.ask_as_lead(path, about, asked, placed, datetime.now().astimezone()):
        print(f"Question {row['number']} has the id {row['id']}: {questions.name(row)}")
    print('The operator sees this on "Needs you". The answers come to this thread.')


def _decide(args: argparse.Namespace, path: Path, board: Board) -> None:
    _leads(path)
    replaces, card = None, None
    if args.replaces and (replaces := decisions.number(args.replaces)) is None:
        raise TaskError("--replaces needs a decision's number, such as D12")
    if args.card:
        card_id = args.card.removeprefix("#")
        card = card_id, _title(path, board, card_id)
    said = (unmarked(args.what), unmarked(args.said), unmarked(args.because))
    about = (card, args.thread, args.question, replaces)
    print(f"D{kept_decisions.write(path, datetime.now().astimezone(), *said, *about)}")


def _decisions(args: argparse.Namespace, path: Path) -> None:
    number = decisions.number(args.words[0]) if len(args.words) == 1 else None
    if number is not None:
        print(decisions.in_full(path, number))
        return
    card = args.card.removeprefix("#") if args.card else None
    print(decisions.listed(decisions.search(path, " ".join(args.words), card)) or "None found.")


def _question(args: argparse.Namespace, path: Path) -> dict[str, Any]:
    """The open question of an agent's with this number. A card has at most one round of them."""
    card = args.card.removeprefix("#")
    every = questions.of_card(path, card)
    rounds = [rows for rows in every if not rows[0]["from_lead"]]
    if not rounds or not any(row["open"] for row in rounds[-1]):
        text = f"card {card_ref(card)} has no open questions"
        if any(row["open"] for rows in every for row in rows):
            text += " of an agent's. The lead's own are only for the operator to answer"
        raise TaskError(text)
    found = next((row for row in rounds[-1] if row["number"] == args.question), None)
    if found is None:
        numbers = ", ".join(str(row["number"]) for row in rounds[-1])
        raise TaskError(f"card {card_ref(card)} has no question {args.question}, only {numbers}")
    return found


def _questions(args: argparse.Namespace, path: Path) -> None:
    if args.id is not None:
        rounds = [questions.round_with(path, args.id)]
    elif args.card:
        card = args.card.removeprefix("#")
        every = questions.of_card(path, card)
        own = [rows for rows in every if rows[0]["from_lead"]]
        rounds = [rows for rows in every if not rows[0]["from_lead"]][-1:]
        rounds += [rows for rows in own if rows is own[-1] or any(row["open"] for row in rows)]
        if not rounds:
            print(f"Card {card_ref(card)} has no questions.")
    else:
        found = [(row["card"], row["attempt"], row["turn"]) for row in questions.still_open(path)]
        rounds = [questions.of_round(path, *asked) for asked in dict.fromkeys(found)]
        if not rounds:
            print("No questions are open.")
    print("\n\n\n".join(questions.listed(rows) for rows in rounds))


def _run(args: argparse.Namespace) -> None:
    if args.command == "login":
        _login(args.access)
        return
    if args.command == "run":  # Before anything is read from the file.
        finish_all(args.project, state_folder())
    project = load_project(args.project)
    board = TRACKERS[project.tracker.kind].connect(project.tracker)
    if args.command == "check":
        print(f"Valid project for {project.tracker.kind} {project.tracker.repo}")
        faults = project.faults().values()
        for warning in filter(None, [wrong_origin(project), *missing_programs(project), *faults]):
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
    elif args.command == "pause":
        _pause(project)
    elif args.command == "resume":
        if resume(state_file(project)):
            print(f"Resumed {project.tracker.repo}. Work goes on at t3rig's next poll.")
        else:
            print(f"{project.tracker.repo} isn't paused.")
    elif args.command == "pair":
        _pair(project)
    elif args.command == "questions":
        _questions(args, state_file(project))
    elif args.command == "decide":
        _decide(args, state_file(project), board)
    elif args.command == "decisions":
        _decisions(args, state_file(project))
    elif args.command == "ask":
        _ask(args, state_file(project), board)
    elif args.command == "withdraw":
        path = state_file(project)
        _leads(path)
        row = questions.withdraw(path, args.id, datetime.now().astimezone())
        print(f"Question {args.id} is withdrawn: {questions.name(row)}")
    elif args.command == "answer":
        path, at = state_file(project), datetime.now().astimezone()
        if args.accept and typed_beside():
            raise TaskError(
                "--accept takes the recommendation, so the text on stdin would be lost. Leave out "
                "one of them"
            )
        row = _question(args, path)
        answer = questions.recommended(row) if args.accept else _typed()
        questions.answer_as_lead(path, row, unmarked(answer), args.because, args.said, at)
        print(f"Question {row['number']} of card {card_ref(row['card'])} has the lead's answer.")
    elif args.command == "pass-on":
        path = state_file(project)
        row = _question(args, path)
        questions.pass_on(path, row, unmarked(_typed()), unmarked(args.recommend), args.choice)
        print(f"Question {row['number']} of card {card_ref(row['card'])} is with the operator.")
    elif args.command == "paper":
        t3, path = T3Code(), state_file(project)
        scheduler = Scheduler(project, board, t3, path, code=code_host(project, board))
        listing = None
        if project.merge_requests:
            with suppress(TrackerError):  # The paper then says that their state is unknown.
                listing = look_up(scheduler)
        facts = gather(scheduler, datetime.now().astimezone(), listing)
        print(publish(scheduler.project, t3, path, facts))
    else:
        # Before anything is changed, in case it doesn't load.
        from t3rig.pages.serving import serve

        if args.interval < 1:
            raise TaskError("interval must be positive")
        path = state_file(project)
        with single_runner(path):
            kept_decisions.fill(path)
            scheduler = Scheduler(project, board, T3Code(), path, code=code_host(project, board))
            if scheduler.paused():
                print("t3rig is paused, so nothing new starts until `t3rig resume`.", flush=True)
            if args.once:
                scheduler.tick()
                with suppress(TrackerError):  # The next run lists them.
                    look(scheduler)
                fill(scheduler)
            elif args.no_page:
                Thread(target=keep_filling, args=(scheduler, args.interval), daemon=True).start()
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
