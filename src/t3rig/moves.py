"""Moving cards, choosing their workflow and answering them from the pages. The tracker still holds
the state: each change is made there first."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse

from t3rig.boards import Card, TrackerError, by_person, card_ref
from t3rig.project import APPROVE
from t3rig.scheduler import answers, unmarked
from t3rig.services import CODE_HOSTS, TRACKERS
from t3rig.snapshot import stop
from t3rig.t3 import T3Error
from t3rig.threads import TaskError

if TYPE_CHECKING:
    from t3rig.page import BoardServer

TARGETS = ("", "ready", "blocked", "done")  # "" is no column. Only t3rig uses the others.
ACCEPT = "For everything not answered above, I accept your recommended answers."
MAX_ANSWER = 30_000  # Characters. The trackers' programs take the text as one argument.


def written(text: str) -> str:
    """The person's text as it can be posted: without t3rig's markers, or it could hide answers,
    and without what no program takes."""
    text = text.replace("\r\n", "\n").replace("\0", "")
    return unmarked(text.encode(errors="replace").decode()).strip()


def is_there(text: str, comments: list[tuple[int, str]]) -> bool:
    """Whether one of these comments is this text. A tracker can change the spaces, and escape a
    line that it would take for a command, such as `/close`."""

    def plain(body: str) -> list[str]:
        return re.sub(r"(?m)^\\/", "/", body.replace("\r", "")).split()

    return any(plain(body) == plain(text) for _, body in comments)


def since_stop(kind: str, comments: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """The comments since the card stopped. t3rig's own is the last thing that happened then."""
    if kind == "questions":
        return answers(comments)
    own = [i for i, (_, text) in enumerate(comments) if text.startswith(("t3rig:", "t3rig ·"))]
    return comments[max(own, default=-1) + 1 :]


def failure(name: str | None, then: str, error: Exception) -> HTTPException:
    """What to tell the person when a service failed, or t3rig itself if there's no `name`: what
    that means for them, and then the program's own error."""
    what = f"{name} can't be reached, or it refused" if name else "t3rig itself had a problem"
    return HTTPException(502, f"{what}. {then} The error: {error}")


def moves(server: "BoardServer") -> APIRouter:
    router = APIRouter(default_response_class=HTMLResponse)
    scheduler = server.scheduler

    @contextmanager
    def fresh(
        card_id: str,
        failed: Callable[[Exception], HTTPException] = lambda error: HTTPException(502, str(error)),
    ) -> Iterator[Card]:
        """The card as the tracker has it now, for one change. The page can be out of date.
        `failed` words what goes wrong."""
        with server.lock, server.changing(f"a change to {card_ref(card_id)}"):
            if server.closing:  # The lock can come late, and a stop doesn't wait for this one.
                raise HTTPException(
                    503, "Nothing was changed: t3rig is being stopped. Try again once it runs"
                )
            try:
                scheduler.cards = {card.id: card for card in scheduler.board.cards()}
                if card_id not in scheduler.cards:
                    raise HTTPException(409, f"{card_ref(card_id)} isn't on the board any more")
                card = scheduler.cards[card_id]
                if card.conflict:
                    raise HTTPException(409, f"{card.ref} is {card.problem}")
                yield card
            except (TrackerError, T3Error, TaskError) as error:
                raise failed(error) from error
            finally:
                server.refresh()  # After a failure too: the page then shows what's really there.

    @router.post("/api/cards/{card_id}/move")
    def move(
        card_id: str,
        origin: Annotated[str, Body(alias="from")],
        to: Annotated[str, Body()],
    ) -> str:
        names = {"": "Not started", **scheduler.project.tracker.states}
        if origin not in names or to not in names:
            raise HTTPException(400, "The board has no such column")
        if to not in TARGETS:
            raise HTTPException(400, f"Only t3rig moves cards to {names[to]}")
        with fresh(card_id) as card:
            if (card.state or "") != origin:
                raise HTTPException(
                    409, f"{card.ref} has moved to {names[card.state or '']} in the meantime"
                )
            scheduler.move(card, to or None)
        return server.fragment("board")

    def waiting(card: Card, key: str, then: str) -> str:
        """The `kind` of the stop that the page showed, if the card still waits there. `then` is
        what to say if the code host fails."""
        names = {None: "Not started", **scheduler.project.tracker.states}
        nothing = "Nothing was posted now"
        if card.state not in ("blocked", APPROVE):
            raise HTTPException(
                409, f"{card.ref} has moved to {names[card.state]} in the meantime. {nothing}"
            )
        now = stop(scheduler, card, scheduler.history.read(cards=[card.id]))
        if now is None:
            raise HTTPException(409, f"{card.ref} is just moving on. {nothing}")
        if now["key"] != key:
            what = "asks something newer" if now["kind"] == "questions" else "has moved on"
            raise HTTPException(409, f"{card.ref} {what} since this was shown. {nothing}")
        if now["kind"] == "questions" and not scheduler.still_asks(scheduler.runs[card.id]):
            raise HTTPException(409, f"{card.ref} was answered in T3 in the meantime. {nothing}")
        if now["kind"] == "approve":
            try:
                request = scheduler.merge_request(card)
            except TrackerError as error:
                host = CODE_HOSTS[scheduler.project.code_host.kind].name
                raise failure(host, then, error) from error
            if request and request.state == "merged":
                raise HTTPException(409, f"{card.ref} is merged, so it goes live. {nothing}")
        return now["kind"]

    @router.post("/api/cards/{card_id}/answer", response_class=PlainTextResponse)
    def answer(
        card_id: str,
        key: Annotated[str, Body()],
        text: Annotated[str, Body()] = "",
        accept: Annotated[bool, Body()] = False,
    ) -> str:
        """What a person does in the tracker: comment, then move the card to Ready. `key` is from
        the stop that the page showed. `accept` says yes to a spec or to recommended answers."""
        text = written(text)
        if len(text) > MAX_ANSWER:
            raise HTTPException(
                400, f"That's {len(text):,} characters. At most {MAX_ANSWER:,} can be posted"
            )
        if text and not by_person(text):
            raise HTTPException(
                400,
                "Nothing was posted: a text that starts with t3rig: or t3rig ·, or has a 🤖 line "
                "at the top or bottom, counts as t3rig's or an agent's, not as yours",
            )
        tracker = TRACKERS[scheduler.project.tracker.kind].name
        kept = " Your text is still in the box." if text else ""
        nothing = f"{card_ref(card_id)} wasn't moved, and nothing was posted now.{kept}"

        def failed(error: Exception) -> HTTPException:
            """Before anything was posted: what fails after that is caught where it happens."""
            names = {TrackerError: tracker, T3Error: "T3"}
            name = next((x for kind, x in names.items() if isinstance(error, kind)), None)
            return failure(name, nothing, error)

        with fresh(card_id, failed) as card:
            kind = waiting(card, key, nothing)
            if accept != (kind == "spec") and not (accept and kind == "questions"):
                raise HTTPException(
                    400,
                    "A comment would approve this spec"
                    if kind == "spec"
                    else f"{card.ref} has no recommended answers to accept",
                )
            if accept and text:
                raise HTTPException(400, "Send the text, or accept without one")
            if not accept and not text and kind != "live":
                raise HTTPException(400, "Write something first")
            if text or kind == "questions":
                said = since_stop(kind, scheduler.board.comments(card_id))
                if accept and said:  # The agent then gets those, and no word on the rest.
                    text = ACCEPT
                if text and not is_there(text, said):
                    try:
                        scheduler.board.comment(card_id, text)
                    except TrackerError as error:
                        then = f"This may not have been posted, and {card.ref} wasn't moved.{kept}"
                        then += " Try again: it's never posted twice."
                        raise failure(tracker, then, error) from error
            ready = scheduler.project.tracker.states["ready"]
            try:
                scheduler.move(card, "ready")
            except TrackerError as error:
                posted = f"Your comment is on {card.ref}, but it" if text else card.ref
                again = "Try again: it isn't posted twice." if text else "Try again."
                then = f"{posted} couldn't be moved to {ready}.{kept} {again}"
                raise failure(tracker, then, error) from error
        return f"{'Posted' if text else 'Accepted' if accept else 'Done'}: {card.ref} is in {ready}"

    @router.post("/api/cards/{card_id}/workflow")
    def workflow(card_id: str, choice: Annotated[str, Body(embed=True)]) -> str:
        if choice and choice not in scheduler.project.selectors:
            raise HTTPException(400, "This project has no such workflow")
        with fresh(card_id) as card:
            if card_id in scheduler.runs:
                raise HTTPException(409, f"t3rig is working on {card.ref}, so its workflow is set")
            chosen = {x for x in card.labels if x.startswith(("workflow::", "task::"))}
            add = choice if choice not in chosen else ""
            old = sorted(chosen - {choice})  # Usually one, but people can put several on a card.
            for label in old or ([None] if add else []):
                scheduler.board.update(card, add=add or None, remove=label)
                add = ""
            labels = card.labels - chosen | ({choice} if choice else set())
            scheduler.cards[card_id] = replace(card, labels=labels)
        return server.fragment("board")

    return router
