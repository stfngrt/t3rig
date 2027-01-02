"""The merge requests as the pages show them: what state each is really in, what happens next and
who does it. The state comes from the code host, and what's next from where the card is."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from t3rig.config.project import APPROVE
from t3rig.pages.snapshot import CONFLICT
from t3rig.services import CODE_HOSTS
from t3rig.services.boards import MERGED, MergeRequest, TrackerError, card_ref
from t3rig.store.finished import named
from t3rig.work.scheduler import Scheduler, now, tried

LABELS = {
    "conflict": "In conflict",
    "behind": "Out of date",
    "failed": "Tests failed",
    "comments": "Open comments",
    "refused": "Refused",
    "running": "Tests running",
    "building": "Still being built or reviewed",
    "unknown": "Unknown",
    "ready": "Ready for you",
}


@dataclass(frozen=True)
class Listing:
    """What the code host last said. The requests' `iid` is as `Scheduler.named` gives it."""

    requests: list[MergeRequest]
    at: str


def look_up(scheduler: Scheduler) -> Listing:
    """Ask the code host. Raises only TrackerError."""
    try:
        found = scheduler.code.merge_requests()
    except (KeyError, TypeError, AttributeError) as error:
        raise TrackerError(f"the code host gave an unexpected answer: {error!r}") from error
    return Listing(named(scheduler, found), now())


def host_state(request: MergeRequest) -> str:
    """What the code host says, as a key of `LABELS`: the first that holds. Only what it calls
    mergeable, with checks that passed or without any, is ready."""
    if request.conflict:
        return "conflict"
    if request.behind:
        return "behind"
    if request.pipeline == "failed":
        return "failed"
    if request.comments:
        return "comments"
    if request.refused:
        return "refused"
    if request.pipeline == "running":
        return "running"
    passed = request.pipeline in {None, "success"}
    return "ready" if request.mergeable and passed else "unknown"


def view(
    scheduler: Scheduler,
    board: dict[str, Any],
    listing: Listing | None,
    paused: bool = False,
    kept: Collection[str] = (),
) -> dict[str, Any]:
    """The board with its merge requests: the open ones, those that wait for the operator first,
    and the last merged ones. Cards in Approve say what state theirs is in. `kept` has the finished
    cards, which have a page too."""
    places = {c["id"]: (c, col["state"]) for col in board["columns"] for c in col["cards"]}
    runs, closed = dict(scheduler.runs), dict(scheduler.closed)
    host = CODE_HOSTS[scheduler.project.code_host.kind].name
    over = {run["mr"]["iid"] for run in runs.values() if "live" in run} | set(closed.values())
    opened, merged = [], []
    for request in listing.requests if listing else []:
        card_id = request.card(places.keys() | runs.keys() | closed.keys())
        card, column = places.get(card_id, (None, None))
        row = {"title": request.title, "url": request.url, "opened": request.opened}
        row |= {
            "ref": card_ref(card_id) if card_id else "",
            "card": f"/cards/{card_id}" if card or card_id in kept else "",
        }
        if request.state == "merged" or request.iid in over:  # The poll can see a merge first.
            label, then = fate(scheduler, request, card_id, card, runs, closed)
            merged.append(row | {"merged": request.merged, "label": label, "next": then})
            continue
        if request.state == "closed":
            continue  # Only among the finished ones: see done.py.
        state = host_state(request)
        if card_id and column != APPROVE and state in {"unknown", "ready"}:
            state = "building" if card else "unknown"
        if not card_id:
            then = without_card(state, request, host)
        elif column == APPROVE:
            again = bool(tried(runs.get(card_id, {}), request))
            then = in_approve(state, request, host, card, paused, again)
        else:
            reason = f"{request.refused}. " if state == "refused" else ""
            then = reason + whereabouts(card, column, board)
        yours = (
            state == "ready"
            or column == "blocked"
            or (column == APPROVE and state in {"comments", "refused"})
        )
        row |= {"passed": passed(request)}
        if request.size:
            row["size"] = request.size
        decides = card if column == APPROVE else None
        row |= {"unreviewed": decides["unreviewed"] if decides else ""}
        row |= {"skipped": decides["skipped"] if decides else {}}
        opened.append(row | {"state": state, "label": LABELS[state], "next": then, "yours": yours})
    opened.sort(key=lambda row: (not row["yours"], datetime.fromisoformat(row["opened"])))
    merged.sort(key=lambda row: (not row["merged"], row["merged"]), reverse=True)
    by_url = {row["url"]: row for row in opened}
    gone = {row["url"] for row in merged}
    by_card = {row["ref"]: row for row in opened if row["ref"]}

    def shown(card: dict[str, Any]) -> dict[str, Any]:
        url = card["merge_request"]
        # Another one from the same branch counts only if the card doesn't link to one.
        request_row = by_url.get(card["tracked"]) or (None if url else by_card.get(card["ref"]))
        if request_row:
            card = card | {"request_label": request_row["label"], "request_url": request_row["url"]}
            if "size" in request_row:
                card["size"] = request_row["size"]
        if not url or card["going_live"]:
            return card
        if row := by_url.get(url):
            waits = not row["yours"] and row["state"] != "unknown"
            need = f"{row['label']}. {row['next']}"
            here = HERE.get(row["state"], row["next"])
            if row["state"] == "ready":
                here = f"{row['passed']}: merge it to approve, or send it back with changes below"
            below = f"{row['label']}. {here}"
            return card | {"need": need, "need_here": below, "waits": waits}
        if url in gone:
            return card | {"need": "", "starts": "Merged: t3rig goes on with it at its next poll"}
        if card["merge_request_closed"]:
            closed = "Its merge request was closed without merging: reopen it, or"
            return card | {
                "need": f"{closed} move the card",
                "need_here": f"{closed} send it back with changes below",
            }
        return card | {"need": f"Unknown. t3rig can't tell what state {host} has it in"}

    columns = [c | {"cards": [shown(card) for card in c["cards"]]} for c in board["columns"]]
    about = {"host": host, "at": listing.at if listing else None}
    return board | {
        "columns": columns,
        "merge_requests": about | {"open": opened, "merged": merged[:MERGED]},
    }


def passed(request: MergeRequest) -> str:
    """What's known of a merge request that can be merged. Nobody has to have reviewed it."""
    return "It has no checks" if request.pipeline is None else "Its checks passed"


def without_card(state: str, request: MergeRequest, host: str) -> str:
    """What's next for a merge request that no builder of t3rig's is on."""
    nobody = "It has no card, so no builder is on it"
    return {
        "ready": f"{passed(request)}. It has no card: merge it, unless the lead is about to",
        "running": "Wait until they have finished",
        "comments": f"They have to be resolved before {host} allows the merge. {nobody}",
        "refused": f"{request.refused}. {nobody}",
        "unknown": f"t3rig can't tell what state {host} has it in",
    }.get(state, nobody)


# In place of what `in_approve` says, on the card's own page, whose button comments and moves it.
HERE = {
    "comments": "Resolve them, or send it back with changes below",
}


def in_approve(
    state: str,
    request: MergeRequest,
    host: str,
    card: dict[str, Any],
    paused: bool,
    again: bool,
) -> str:
    """What's next for a merge request whose card waits in Approve. `again`: its builder was sent
    back for this once already."""
    if state == "ready":
        return (
            f"{passed(request)}: merge it to approve, or comment on it and move the card to Ready"
        )
    if state == "running":
        return "Wait until they have finished"
    if state == "comments":
        return "Resolve them, or move the card to Ready to send it back to the builder"
    if state == "refused":
        return f"{request.refused}. {host} doesn't allow the merge until that's settled"
    if state == "unknown":
        return f"t3rig can't tell what state {host} has it in"
    if not card["started_here"]:
        return "t3rig has no record of its card, so no builder is on it"
    when = "after resume" if paused else "at t3rig's next poll"
    if again:
        return f"Its builder was on it once already, so its card will need an answer {when}"
    return f"It goes back to its builder {when}"


def whereabouts(card: dict[str, Any] | None, column: str | None, board: dict[str, Any]) -> str:
    """Who is on a card that isn't in Approve, or what it waits for."""
    if card is None:
        return "Its card isn't on the board, so no builder is on it"
    if column == "blocked":
        return "It stopped, and its card needs an answer"
    if card["need"]:
        return f"Its card needs you. {card['need']}" if column == CONFLICT else card["need"]
    if card["starts"]:
        return f"Its card {card['starts'][0].lower()}{card['starts'][1:]}"
    if card["waiting_for"]:
        return f"Its card waits for {', '.join(card['waiting_for'])}"
    current = next((s["task"] for s in card["steps"] if s["result"] == "current"), None)
    if current:
        return "Its builder is on it" if card["building"] else f"Wait: {current} is at work on it"
    if card["started_here"]:
        return "Its card goes on at t3rig's next poll"
    if column == "ready":
        return "Its card waits in Ready"
    name = next(c["name"] for c in board["columns"] if c["state"] == column)
    return f"No builder is on it: its card is in {name}"


def fate(
    scheduler: Scheduler,
    request: MergeRequest,
    card_id: str | None,
    card: dict[str, Any] | None,
    runs: dict[str, dict],
    closed: dict[str, str],
) -> tuple[str, str]:
    """Whether a merged merge request is live, as far as t3rig knows, and what's next."""
    if not scheduler.project.go_live:
        return "Merged", ""
    live = {i: run for i, run in runs.items() if "live" in run}
    failed = [i for i, run in live.items() if run["state"] == "blocked"]
    run = runs.get(card_id or "", {})
    if "live" in run and run["mr"]["iid"] == request.iid:
        if card_id in failed:
            return "Going live failed", "Its card says why. Move it to Ready to try again"
        if failed:
            return "Going live", f"It waits for {card_ref(failed[0])}, whose going live failed"
        return "Going live", "t3rig is bringing it into use"
    if request.iid in closed.values():
        return "Running", ""
    mine = run["mr"]["iid"] == request.iid if "mr" in run else card_id not in closed
    if run and mine:  # Merged before its card was finished, or since the last poll.
        waits = bool(card) and card["need"] and run["state"] == "blocked"
        return "Not live yet", (
            "Its card needs an answer first" if waits else "It goes live once its card is finished"
        )
    if card_id:
        return "Unknown", "t3rig has no record of whether it's live"
    return "Unknown", "It had no card, so t3rig doesn't know whether it's live"
