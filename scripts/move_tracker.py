"""Move this project's cards from GitLab to GitHub, where its code is. The lead runs it once, while
t3rig is stopped:

    uv run python scripts/move_tracker.py tasks.yaml new.yaml        # Only says what it would do.
    uv run python scripts/move_tracker.py tasks.yaml new.yaml --go

`tasks.yaml` is the one in use, and `new.yaml` the same with the new `tracker`. Each open card
becomes a GitHub issue in no column, and the old one is closed with a link to it. What t3rig keeps
of the finished cards is copied into files for the new tracker, so the old files stay as they were.

It can be run again after a failure: a new issue says where it's from, so no card is made twice.
"""

import argparse
import os
import re
import sqlite3
import sys
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any

from t3rig.config.project import Project, load_project
from t3rig.services import repo_address
from t3rig.services.boards import Card, TrackerError
from t3rig.services.github import GitHub
from t3rig.services.gitlab import GitLab
from t3rig.store.finished import fill_card, rows
from t3rig.store.state import database, load_state, running, save_state, single_runner
from t3rig.t3.threads import TaskError
from t3rig.work.prompts import is_there, unmarked
from t3rig.work.scheduler import state_file

LONGEST = 65_536  # Characters of an issue's text that GitHub takes.
KEPT = (".lead.json", ".pause.json", ".paper.json")  # Beside the state and the database.
# What has to change in a text that moves. The first part is left alone: code, links and addresses.
CHANGED = re.compile(
    r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`\n]*`|\[[^\]\n]*\]\([^)\n]*\)|https?://\S+"
    r"|(?<!GitHub )(?<![\w/&#])#(?P<card>\d+)\b|(?<![\w/.])@(?P<name>\w[\w-]*)",
    re.DOTALL,
)


@dataclass
class Plan:
    """What is to be moved."""

    here: GitLab
    there: GitHub
    state: Path  # The old tracker's state file,
    target: Path  # and the new one's.
    saved: dict[str, Any]  # What's in the old one.
    bodies: dict[str, str]  # The text of each new issue, by its card.
    cards: list[Card]  # The open ones, in their order.
    moved: dict[str, tuple[str, str]]  # By card, the new one's number and link.
    known: set[str]  # Every card of the old tracker that t3rig knows something of.


def text_for_github(text: str, url: str) -> str:
    """A text from the card at `url`, so that it means the same on GitHub: `#12` is another thing
    there, a name with an @ is another person, and GitLab's short addresses lead nowhere."""
    text = re.sub(r"(?<=\]\()/uploads/", f"{url.partition('/-/')[0]}/uploads/", text)

    def change(found: re.Match[str]) -> str:
        if card := found["card"]:
            return f"[#{card}]({re.sub(r'[0-9]+$', card, url)})"
        return f"`{found[0]}`" if found["name"] else found[0]

    return CHANGED.sub(change, text)


def body_of(card: Card, notes: list[dict[str, Any]]) -> str:
    """The new issue's text: the card's, where it's from, and its comments. They're no comments on
    the new one, where t3rig would take them for the operator's answers."""
    pieces = [text_for_github(card.body, card.url).strip(), "---", f"Moved from {card.url}."]
    if notes:
        pieces.append("## Comments from there")
    for note in notes:
        at = datetime.fromisoformat(note["created_at"]).astimezone(UTC)
        said = text_for_github(unmarked(note["body"]), card.url).strip()
        pieces.append(f"**{note['author']['name']}, {at.day} {at:%B %Y, %H:%M} UTC:**")
        pieces.append("\n".join(f"> {line}".rstrip() for line in said.splitlines()))
    return "\n\n".join(filter(None, pieces))


def moved_before(there: GitHub, issues: list[dict[str, Any]], repo: str) -> dict[str, tuple]:
    """The cards that an earlier run made issues of, by the line in their text. Anyone can open an
    issue, so only the own account's count."""
    line = re.compile(rf"(?m)^Moved from https://\S+/{re.escape(repo)}/-/\w+/(\d+)\.\r?$")
    found = {}
    for row in issues:
        if "pull_request" not in row and (said := line.findall(row.get("body") or "")):
            if there.is_own((row.get("user") or {}).get("id")):
                found.setdefault(said[-1], (str(row["number"]), row["html_url"]))
    return found


def reading(state: Path) -> sqlite3.Connection:
    """The old database, which can't be changed through this."""
    return sqlite3.connect(f"{state.with_suffix('.db').absolute().as_uri()}?mode=ro", uri=True)


def look(old: Project, new: Project) -> Plan:
    """Read everything, change nothing, and refuse what can't be moved."""
    kinds = (old.tracker.kind, new.tracker.kind, new.tracker.project_id)
    if kinds != ("gitlab", "github", None) or not old.apart or new.apart:
        raise TaskError("this only moves cards from GitLab to the GitHub repository of the code")
    if repo_address(old.code_host) != repo_address(new.code_host):
        raise TaskError("the two files have different repositories for the code")
    here, there = GitLab(old.tracker), GitHub(new.tracker)
    state, target = state_file(old), state_file(new)
    if not state.exists() or not state.with_suffix(".db").exists():
        raise TaskError(f"t3rig has kept nothing for {repo_address(old.tracker)}")
    if there_already := sorted(path.name for path in target.parent.glob(f"{target.stem}.*")):
        raise TaskError(f"{target.parent} already has {', '.join(there_already)}")
    saved = load_state(state)
    if busy := sorted({*saved.get("runs", {}), *saved.get("places", {}), *saved.get("ended", {})}):
        raise TaskError(f"still being worked on: {listed(busy)}")
    cards = here.cards()
    if placed := [card.id for card in cards if card.conflict or card.state not in (None, "ready")]:
        raise TaskError(f"in a column: {listed(placed)}. Close them or take them out of it first")
    opened = here.pages("/issues?state=opened")
    if secret := [str(row["iid"]) for row in opened if row.get("confidential")]:
        raise TaskError(f"confidential, and GitHub shows issues to everyone: {listed(secret)}")
    if doubled := [card.id for card in cards if len(tags(card)) > 1]:
        raise TaskError(f"more than one workflow or task label: {listed(doubled)}")
    issues = list(there.pages("/issues?state=all&sort=created&direction=asc"))
    moved = moved_before(there, issues, old.tracker.repo)
    with closing(reading(state)) as db:
        worked = {card for (card,) in db.execute("SELECT card FROM steps")}
        worked |= {card for (card,) in db.execute("SELECT card FROM open_cards")}
        copied = {card for (card,) in db.execute("SELECT card FROM finished_cards")}
    open_ = {card.id for card in cards}
    if unkept := worked - copied - open_ - moved.keys():
        raise TaskError(
            f"ended without a copy: {listed(sorted(unkept))}. Let t3rig run for two polls first"
        )
    known = worked | copied | open_ | moved.keys()
    highest, newest = max(map(int, known), default=0), max((x["number"] for x in issues), default=0)
    if newest < highest:
        raise TaskError(
            f"GitHub's next number is {newest + 1}, and there was a card #{highest}: two would "
            "have the same number"
        )
    bodies = {
        card.id: body_of(card, here.written(f"/issues/{card.id}"))
        for card in cards
        if card.id not in moved
    }
    if long := [card for card, body in bodies.items() if len(body) > LONGEST]:
        raise TaskError(f"too long for GitHub, with the comments: {listed(long)}")
    return Plan(here, there, state, target, saved, bodies, cards, moved, known)


def listed(cards: Sequence[str]) -> str:
    return ", ".join(f"#{card}" for card in cards)


def tags(card: Card) -> list[str]:
    return [label for label in card.labels if label.startswith(("workflow::", "task::"))]


def move(plan: Plan, card: Card) -> None:
    """Make the new issue, if there's none yet, and close the old one with a link to it."""
    if card.id not in plan.moved:
        label = next(iter(tags(card)), None)
        made = plan.there.create(card.title, plan.bodies[card.id], label)
        plan.moved[card.id] = made.id, made.url
    url = plan.moved[card.id][1]
    said = f"🤖 The move to GitHub\n\nThis card goes on at {url}."
    if not is_there(said, plan.here.comments(card.id)):
        plan.here.comment(card.id, said)
    plan.here.close(card)
    print(f"#{card.id} is now {url}", flush=True)


def copy_database(plan: Plan, old: Project, copy: Path) -> None:
    """A copy beside the state file `copy`, where every finished card has all it will ever have:
    what's missing is asked for now, since t3rig won't ask the old tracker again."""
    copy.with_suffix(".db").touch(mode=0o600)
    with (
        closing(reading(plan.state)) as db,
        closing(sqlite3.connect(copy.with_suffix(".db"))) as new,
    ):
        db.backup(new)
    with database(copy) as db:
        waiting = rows(db, "SELECT * FROM finished_cards WHERE again IS NOT NULL")
    asking = SimpleNamespace(
        board=plan.here, project=old, path=copy, clock=lambda: datetime.now(UTC)
    )
    for card in waiting:
        if not fill_card(asking, card):
            raise TaskError(f"couldn't read the comments of the finished card #{card['card']}")


def change_database(plan: Plan, old: Project, new: Project, copy: Path) -> None:
    """Make the copy the new tracker's. What t3rig has of a card that moved goes with it."""
    with database(copy) as db:
        for card, (number, url) in plan.moved.items():
            db.execute("UPDATE steps SET card = ?, url = ? WHERE card = ?", (number, url, card))
            values = (number, url, card)
            db.execute("UPDATE questions SET card = ?, card_url = ? WHERE card = ?", values)
            db.execute("UPDATE decisions SET card = ? WHERE card = ?", (number, card))
            # From when it was taken off the board once. It's open.
            db.execute("DELETE FROM finished_cards WHERE card = ?", (card,))
        db.execute("DELETE FROM open_cards")
        db.executemany("INSERT INTO former_cards VALUES (?)", [(card,) for card in plan.known])
        db.execute("INSERT INTO former_state VALUES (?)", (plan.state.stem,))
        for url, iid in db.execute("SELECT url, iid FROM merge_requests WHERE iid > ''").fetchall():
            values = (renamed(iid, old, new), url)
            db.execute("UPDATE merge_requests SET iid = ? WHERE url = ?", values)


def renamed(iid: str, old: Project, new: Project) -> str:
    """A merge request's or a comment's id as `Scheduler.named` has it now: with its repository if
    that isn't the tracker's."""
    if ":" not in iid:  # From when the code was on GitLab too.
        return f"{repo_address(old.tracker)}:{iid}"
    return iid.removeprefix(f"{repo_address(new.tracker)}:")


def new_state(saved: dict[str, Any], old: Project, new: Project) -> dict[str, Any]:
    """What still counts of the old state. The rest is about GitLab's comments and its board."""
    closed = {card: renamed(iid, old, new) for card, iid in saved.get("closed", {}).items()}
    given = [renamed(key, old, new) for key in saved.get("given_code", [])]
    kept = {key: saved[key] for key in ("mail", "heard_code", "spoke") if key in saved}
    return {"closed": closed, "given_code": given} | kept


def go(plan: Plan, old: Project, new: Project) -> None:
    with TemporaryDirectory(dir=plan.target.parent, prefix="moving-") as folder:
        copy = Path(folder) / plan.target.name
        copy_database(plan, old, copy)
        for line in plan.there.setup(new.selectors):  # The new issues need the workflow labels.
            print(f"Created {line}")
        for card in plan.cards:
            move(plan, card)
        change_database(plan, old, new, copy)
        for end in KEPT:
            if (path := plan.state.with_suffix(end)).exists():
                copyfile(path, copy.with_suffix(end))
        save_state(copy, new_state(plan.saved, old, new))
        for path in sorted(Path(folder).iterdir()):
            os.replace(path, plan.target.parent / path.name)


def describe(plan: Plan) -> None:
    for card in plan.cards:
        about = f"#{card.id} {card.title}"
        if card.id in plan.moved:
            print(f"{about}: {plan.moved[card.id][1]} is there already. Close the old one.")
            continue
        label = "".join(f" with {tag}" for tag in tags(card))
        ready = ". It's in Ready, and the new one won't be" if card.state else ""
        print(f"{about}: a new issue{label}, {len(plan.bodies[card.id])} characters{ready}")
    with closing(reading(plan.state)) as db:
        for table in ("finished_cards", "decisions", "questions", "papers", "devices"):
            (count,) = db.execute(f"SELECT count(*) FROM {table}").fetchone()
            print(f"{table}: {count}")
    print(f"{plan.state} stays, and {plan.target} is the new one")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("old", type=Path, help="the tasks.yaml in use")
    parser.add_argument("new", type=Path, help="the one with the new tracker")
    parser.add_argument("--go", action="store_true", help="do it, instead of only saying what")
    args = parser.parse_args(argv)
    try:
        old, new = load_project(args.old), load_project(args.new)
        state = state_file(old)
        if not args.go:
            describe(look(old, new))
            print("Nothing was changed. --go does it" + "; stop t3rig first" * bool(running(state)))
            return 0
        with single_runner(state):
            plan = look(old, new)
            go(plan, old, new)
        print(f"Done: {plan.target}. Now change tasks.yaml as in {args.new}, and start t3rig")
        return 0
    except (TaskError, TrackerError, OSError, sqlite3.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
