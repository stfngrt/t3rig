"""The board as plain data, for the pages and the paper."""

import json
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from typing import Any

from t3rig.config.project import APPROVE, Project
from t3rig.services.boards import Card, card_ref
from t3rig.t3.mcp import SignIn
from t3rig.t3.threads import TaskError
from t3rig.work import questions
from t3rig.work.prompts import digest, fingerprint
from t3rig.work.scheduler import Run, Scheduler, by_id, planned, unreviewed

MOVING = ("ready", "running", "review")  # Where a card is once it has been moved to Ready.
CONFLICT = "conflict"  # Stands in for the state of a card with several columns' labels.


def starts(scheduler: Scheduler) -> dict[str, str]:
    """What the cards in line wait for, by id: each builder that waits for a place, the first card
    in Ready, and the first one that builds nothing to merge, if it can go past those before it.
    Also when an agent that a usage limit stopped goes on."""
    waiting = scheduler.builders()
    queue = [
        card
        for card in scheduler.cards.values()
        if scheduler.queued(card) and card.id not in scheduler.places
    ]

    def when(ahead: list[str], event: Callable[[str], str]) -> str:
        needed = len(ahead) - scheduler.project.parallel + 1
        if needed < 1:
            return "Starts next"
        events = [event(card_id) for card_id in ahead]
        if needed in {1, len(events)}:
            return f"Starts when {(' or ' if needed == 1 else ' and ').join(events)}"
        return f"Starts when {needed} of these are over: {', '.join(events)}"

    def over(card_id: str) -> str:
        return until(scheduler, card_id)

    taken = sorted(scheduler.taken(), key=by_id)
    notes = {i: when(taken + waiting[:n], over) for n, i in enumerate(waiting)}
    if queue and scheduler.builds(queue[0]):
        notes[queue[0].id] = when(taken + waiting, over)
    free = next((card for card in queue if not scheduler.builds(card)), None)
    ahead, room = scheduler.ahead()
    if free and (free is queue[0] or not room):
        notes[free.id] = when(ahead, idle)
    return notes | limits(scheduler)


def limits(scheduler: Scheduler) -> dict[str, str]:
    """When each card goes on whose agent a usage limit stopped, by id, on this machine's clock."""
    notes = {}
    for card in scheduler.cards.values():
        at = scheduler.runs.get(card.id, {}).get("limit")
        if at and not card.conflict:
            moment = datetime.fromisoformat(at)
            far = moment - scheduler.clock() >= timedelta(days=1)
            moment = moment.astimezone()
            day = f"{moment.day} {moment:%B} " if far else ""
            notes[card.id] = f"Goes on {day}at {moment:%H:%M}, after the usage limit"
    return notes


def after_resume(scheduler: Scheduler, card: Card, run: Run | None, note: str) -> str:
    """In place of a note from `starts` while t3rig is paused: what the card does after resume, if
    it would start or go on now."""
    if card.conflict:
        return ""
    if run and "limit" in run:
        return "Goes on after resume"
    if note:
        return note.replace("Starts next", "Starts after resume").replace(
            "Starts when", "Starts after resume, once"
        )
    if run is None:
        return (
            "Starts after resume" if card.state == "ready" and card.id in scheduler.places else ""
        )
    if "live" in run or "target" in run or not scheduler.in_place(card, run):
        return ""
    held = card.state == "ready"  # An answer, or a no at the merge request.
    at_work = "thread" in run or "passed" in run or run["state"] in {"blocked", APPROVE}
    if held or not at_work and scheduler.children_done(run):
        return "Goes on after resume"
    return ""


def held(board: dict[str, Any]) -> dict[str, Any]:
    """The board while t3rig is paused: no card promises a start."""

    def shown(card: dict[str, Any]) -> dict[str, Any]:
        later = card["after_resume"]
        return card | {"starts": later} | ({"waiting_for": []} if later else {})

    columns = [c | {"cards": [shown(card) for card in c["cards"]]} for c in board["columns"]]
    return board | {"columns": columns}


def idle(card_id: str) -> str:
    """What ends an agent's work on a card."""
    return f"{card_ref(card_id)}'s agents are done or ask something"


def until(scheduler: Scheduler, card_id: str) -> str:
    """What ends a card's hold on its place."""
    run, ref = scheduler.runs.get(card_id, {}), card_ref(card_id)
    if card_id not in scheduler.places and not scheduler.awaits_place(card_id, run):
        return idle(card_id)
    if "live" in run:
        return f"{ref} is live"
    return f"{ref} is merged"


def chosen(card: Card) -> set[str]:
    """The card's labels that choose a workflow or a role. More than one starts nothing."""
    return {label for label in card.labels if label.startswith(("workflow::", "task::"))}


def what_runs(project: Project, choice: str) -> str:
    """What a new card with this label goes through, in words. "" is the default workflow."""
    try:
        flow = project.select(frozenset({choice} if choice else ()))[1]
    except TaskError:
        return "this project has no default workflow, so nothing starts without one"
    steps = [project.tasks[flow.steps[i]] for i in project.upcoming(flow)]
    names = [step.name for step in steps]
    said = f"{', '.join(names[:-1])}, then {names[-1]}" if names[1:] else names[0]
    if flow.then:
        if author := next((step for step in steps if step.writes_spec), None):
            said = f"an agent {'asks you and ' if author.talks else ''}writes a spec"
        return f"{said}. You approve it before anything is built"
    return said if any(step.returns_to for step in steps) else f"{said}, without a review"


def goes_back(scheduler: Scheduler, card: Card, last: dict[str, Any]) -> str:
    """Who gets a card in Ready that the person sent back. `last` is its last step."""
    run = scheduler.runs.get(card.id)
    if card.state != "ready":
        return ""
    if run:
        return "Goes back to its builder" if run["state"] == APPROVE and "live" not in run else ""
    spec = last.get("result") == "done" and planned(scheduler.project, last)
    return "Goes back to its author" if spec and last["workflow"] in chosen(card) else ""


def stop(scheduler: Scheduler, card: Card, records: list[dict]) -> dict[str, Any] | None:
    """Where a card waits for the person's word, or None. `records` are its steps, the last one
    last. `key` tells this stop from any other, so that an answer can't reach a later one. `since`
    is when it began, if t3rig knows. `workflow` is its last step's. `returned`: a spec has its
    author's label again, so moving it to Ready doesn't approve it. `kind` is one of:

    - questions: a conversation's question round
    - spec: a finished spec, which moving the card to Ready approves, unless it's `returned`
    - live: going live didn't finish, and moving it to Ready tries again
    - approve: it waits at its merge request
    - stopped: anything else in Needs answer"""
    run, last = scheduler.runs.get(card.id), records[-1] if records else {}
    about: Any = [last.get(name) for name in ("attempt", "task", "round", "started", "ended")]
    since = last.get("ended")
    if card.conflict or run and ("target" in run or run["state"] != card.state):
        return None  # On its way to another column.
    returned = False
    if card.state == "blocked":
        choice = None
        with suppress(TaskError):
            choice = scheduler.project.select(card.labels)[0]
        author = last.get("workflow")
        # Also beside another label: a tracker can fail between adding one and removing the other.
        returned = author is not None and (choice == author or author in card.labels)
        if run and "live" in run:
            kind = "live"
        elif run:
            kind, about, since = "questions", run.get("asked"), run.get("asked_at")
        elif (
            (choice or returned)
            and last.get("result") == "done"
            and planned(scheduler.project, last)
        ):
            kind, about = "spec", [about, digest(card)]  # The yes is to this very text.
        else:
            kind = "stopped"
            if choice is None:
                since = None  # It didn't start, so its last step was long ago.
    elif run and card.state == APPROVE and "live" not in run:
        kind = "approve"
    else:
        return None
    key = fingerprint(json.dumps([kind, about]))[:16]
    found = {"kind": kind, "key": key, "since": since, "workflow": last.get("workflow")}
    return found | {"returned": returned and kind == "spec"}


def places_wanted(scheduler: Scheduler) -> bool:
    """Whether a card that builds really waits for a place now."""
    in_line = any(
        scheduler.queued(card) and card.id not in scheduler.places and scheduler.builds(card)
        for card in scheduler.cards.values()
    )
    return scheduler.full() and (bool(scheduler.builders()) or in_line)


def snapshot(scheduler: Scheduler) -> dict[str, Any]:
    """The board as plain data: every column's cards, each with the steps it has been through."""
    project = scheduler.project
    attempts: dict[str, list[dict]] = {}
    every: dict[str, list[dict]] = {}
    for record in scheduler.history.read(cards=scheduler.cards):
        every.setdefault(record["card"], []).append(record)
        steps = attempts.setdefault(record["card"], [])
        if steps and steps[-1]["attempt"] != record["attempt"]:
            steps.clear()  # Only the card's latest attempt.
        steps.append(record)
    names = {"": "Not started", **project.tracker.states}
    if any(card.conflict for card in scheduler.cards.values()):
        names = {CONFLICT: "Two columns", **names}
    notes, wanted = starts(scheduler), places_wanted(scheduler)
    columns: dict[str, list[dict]] = {state: [] for state in names}
    for card in scheduler.cards.values():
        run = scheduler.runs.get(card.id)
        records = attempts.get(card.id, [])
        waits_at = stop(scheduler, card, records)
        if run and (not records or records[-1]["attempt"] != run.get("attempt")):
            records = []
        steps = [
            {"task": r["task"], "round": r["round"], "result": r["result"], "link": r["link"]}
            for r in records
        ]
        # Its agent waits for an answer.
        talking = bool(run) and run["state"] == "blocked" and "live" not in run
        spec = bool(waits_at) and waits_at["kind"] == "spec"
        to_approve = spec and not waits_at["returned"]
        working, upcoming = False, []
        if run:
            working = "thread" in run and "target" not in run
            upcoming = to_come(scheduler, run)
        elif card.state in {None, "ready"} and not card.conflict:
            steps = []
            with suppress(TaskError):
                flow = project.select(card.labels)[1]
                upcoming = [flow.steps[i] for i in project.upcoming(flow)]
        for index, task in enumerate(upcoming):
            current = working and index == 0
            steps.append(
                {
                    "task": task,
                    "round": run["round"] if run and index == 0 else 1,
                    "result": "current" if current else "next",
                    "link": run.get("link") if run and current else None,
                }
            )
        back, note = goes_back(scheduler, card, (records or [{}])[-1]), notes.get(card.id, "")
        if back:
            note = back if note in {"", "Starts next"} else f"{back}. {note}"
        choice = (run or {}).get("choice") or (records[-1]["workflow"] if records else None)
        going_live = bool(run) and "live" in run
        decides = to_approve or card.state == APPROVE and not card.conflict and not going_live
        unseen, skipped = "", {}
        if decides and choice:
            unseen, skipped = unreviewed(project, every.get(card.id, []), choice)
        shown = {
            "id": card.id,
            "ref": card.ref,
            "title": card.title,
            "url": card.url,
            "steps": steps,
            "workflow": next(
                (x for x in card.labels if x.startswith(("workflow::", "task::"))), ""
            ),
            "started_here": run is not None,
            "needs_input": card.id in scheduler.asking and not card.conflict,
            "talking": talking and card.state == "blocked",
            "waiting_for": [card_ref(str(n)) for n in (run or {}).get("children", [])],
            "starts": note,
            "after_resume": after_resume(scheduler, card, run, notes.get(card.id, "")),
            "started": (run or {}).get("started"),
            "spec": spec,  # It waits with a finished spec, and
            "to_approve": to_approve,  # the person can approve it.
            "stop": waits_at,
            # Which round its agent waits at. See `rounds`.
            "asked": [run["attempt"], run.get("asked")] if talking and waits_at else None,
            # It keeps the place that another card waits for.
            "holds_up": wanted and card.id in scheduler.places,
            "reason": records[-1]["text"]
            if records
            and card.state == "blocked"
            and not talking
            and records[-1]["result"]
            not in {"done", "skipped"}  # The card's last comment says why, then.
            else "",
            "unknown": run is None and card.state in {"running", "review"},
            "merge_request": (run or {}).get("mr", {}).get("url")
            if card.state == APPROVE
            else None,
            # The one t3rig knows from the card's last time in Approve, also while it's built again.
            "tracked": (run or {}).get("mr", {}).get("url"),
            "merge_request_closed": bool((run or {}).get("closed")),
            "going_live": going_live and card.state == APPROVE,
            # Whether the work the person decides about was reviewed, as in the card's comment.
            "unreviewed": unseen,
            "skipped": skipped,  # The checks that were skipped, with why.
            # Whether its builder is at work, or next.
            "building": run is not None and run["step"] == scheduler.place_from(run),
            "waits": False,  # What it needs isn't from the person just now. See `merges.view`.
        }
        if card.conflict:
            wrong = card.problem[0].upper() + card.problem[1:]
            columns[CONFLICT].append(shown | {"need": wrong})
        else:
            columns[card.state or ""].append(shown | {"need": need(shown, card.state)})
    return {
        "project": project.tracker.repo,
        "columns": [
            {"state": state, "name": name, "cards": columns[state]} for state, name in names.items()
        ],
    }


def rounds(scheduler: Scheduler, board: dict[str, Any]) -> dict[str, Any]:
    """The board with the questions of each round as they are right now, which can be newer than the
    board. A card needs the person only for those that are with them."""

    def shown(card: dict[str, Any]) -> dict[str, Any]:
        attempt, turn = card["asked"] or (None, None)
        found = questions.of_round(scheduler.path, card["id"], attempt, turn) if turn else []
        if not found:
            return card
        views = [questions.view(row) for row in found]
        waiting = [q for q in views if q["open"]]
        mine = [q for q in waiting if q["holder"] == questions.OPERATOR]
        lead = [q for q in waiting if q["holder"] == questions.LEAD]
        need, starts = "", "Its questions are answered, so it goes on at t3rig's next poll"
        if mine:
            need, starts = f"Its agent asks you {many(len(mine))}", ""
        elif lead:
            starts = f"Its agent asks {many(len(lead))}, with the lead for now"
        elif scheduler.paused():
            starts = "Its questions are answered. Goes on after resume"
        if card["needs_input"]:
            need = card["need"]
        step = found[0]["step"]
        about = {"mine": mine, "lead": lead, "answered": [q for q in views if not q["open"]]}
        return card | {"need": need, "starts": starts, "round": about | {"step": step}}

    columns = [c | {"cards": [shown(card) for card in c["cards"]]} for c in board["columns"]]
    return board | {"columns": columns}


def with_lead(scheduler: Scheduler, board: dict[str, Any]) -> dict[str, Any]:
    """The board with the lead's own open questions, as they are right now: `asks` of a card for
    those about it, and `asks` of the board for the rest, also about a card that isn't on it. It
    comes last, since such a card needs the person now, whatever else it waits for."""
    about: dict[str, list[dict[str, Any]]] = {}
    for found in questions.lead_open(scheduler.path):
        views = [questions.view(row) for row in found]
        first, mine = views[0], [q for q in views if q["open"]]
        given = [q for q in views if q["answered"]]
        # As a card with its round, for the same parts of the page.
        shown = {
            "id": f"asks-{first['id']}",
            "round": {"mine": mine, "lead": [], "answered": given},
        }
        shown |= {key: first[key] for key in ("card", "ref", "card_title", "card_url", "asked")}
        about.setdefault(first["card"], []).append(shown)

    def shown(card: dict[str, Any]) -> dict[str, Any]:
        asks = about.pop(card["id"], [])
        if not asks:
            return card | {"asks": []}
        need = f"The lead asks you {many(open_in(asks))}"
        more = {key: f"{need}. {card[key]}" for key in ("need", "need_here") if card.get(key)}
        return card | {"need": need} | more | {"asks": asks, "waits": False}

    columns = [c | {"cards": [shown(card) for card in c["cards"]]} for c in board["columns"]]
    rest = sorted((ask for asks in about.values() for ask in asks), key=lambda ask: ask["asked"])
    return board | {"columns": columns, "asks": rest}


def open_in(asks: list[dict[str, Any]]) -> int:
    return sum(len(ask["round"]["mine"]) for ask in asks)


def many(count: int) -> str:
    return f"{count} question{'' if count == 1 else 's'}"


def to_come(scheduler: Scheduler, run: Run) -> list[str]:
    """The steps of a run from the one it's at, without checks that won't look any more."""
    steps, at = run["steps"], run["step"]
    here = steps[at : at + 1] if "thread" in run else []  # It finishes, whatever changed since.
    left = scheduler.project.upcoming(scheduler.flow(run), at + len(here), run.get("checked"))
    return here + [steps[i] for i in left]


def need(card: dict[str, Any], state: str | None) -> str:
    """What a card needs from the person, or nothing. One that `waits` has this too."""
    if card["needs_input"]:
        return "Its agent asks something in T3"
    if card["talking"]:
        return "Its agent asks you something"
    if card["to_approve"]:
        return "Its spec is ready: read it, then approve it"
    if card["spec"]:
        return "Its spec goes back to its author: say what should change"
    if card["going_live"]:
        return ""
    if card["merge_request"]:
        return "Its merge request is open"  # `merges.view` says what state it's in.
    if state == "blocked":
        return "Waiting for your answer"
    return "Not started by this t3rig: check it, then move it to Ready" if card["unknown"] else ""


def needing(board: dict[str, Any]) -> list[dict[str, Any]]:
    """What "Needs you" lists: also cards in Approve whose merge request only has to wait."""
    return [card for column in board["columns"] for card in column["cards"] if card["need"]]


def in_order(board: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """`needing`, as "Needs you" shows it: first the cards that hold up others, then the rest, and
    last those that only have to wait. In each, the longest wait first, and then those whose wait
    isn't known."""

    def longest(card: dict[str, Any]) -> tuple[bool, str]:
        since = (card["stop"] or {}).get("since")
        if not card["stop"] and card.get("asks"):
            since = card["asks"][0]["asked"]
        return not since, since or ""

    groups: dict[str, list[dict[str, Any]]] = {"holding": [], "rest": [], "waiting": []}
    for card in sorted(needing(board), key=longest):
        name = "waiting" if card["waits"] else "holding" if card["holds_up"] else "rest"
        groups[name].append(card)
    return groups


def urgent(board: dict[str, Any]) -> list[dict[str, Any]]:
    """The cards that wait for the person now. Only these are counted."""
    return [card for card in needing(board) if not card["waits"]]


def about_sign_in(sign_in: SignIn) -> str:
    """What the person should know of the T3 sign-in now, or nothing."""
    if not sign_in.urgent:
        return ""
    if sign_in.problem:
        return "T3 sign-in can't be used"
    ends = datetime.fromisoformat(sign_in.ends)
    return f"T3 sign-in {'ended' if sign_in.ended else 'ends'} {ends.day} {ends:%B}"


def summary(board: dict[str, Any], sign_in: str = "") -> list[str]:
    """The board in one line, with what `about_sign_in` says."""
    cards = {column["state"]: column["cards"] for column in board["columns"]}
    needs = len(urgent(board))
    active = len(cards["running"]) + len(cards["review"])
    queued = len(cards["ready"])
    cards_need = f"{needs} {'card needs' if needs == 1 else 'cards need'} you" if needs else ""
    asks = open_in(board.get("asks", []))  # Those about a card are in the count of cards.
    lead_asks = f"The lead asks you {many(asks)}" if asks else ""
    return [
        *(list(filter(None, [cards_need, lead_asks, sign_in])) or ["All clear"]),
        f"{active} in progress" if active else "Nothing in progress",
        f"{queued} ready" if queued else "Nothing ready",
    ]
