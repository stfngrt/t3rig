"""Moving cards, choosing their workflow and answering them from the pages, and changing the lead's
entries in "Decisions". The tracker still holds the state: each change is made there first."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

from t3rig.config.project import APPROVE
from t3rig.pages.snapshot import many, stop
from t3rig.services import CODE_HOSTS, TRACKERS
from t3rig.services.boards import Card, TrackerError, by_person, card_ref
from t3rig.store import decisions
from t3rig.t3.threads import TaskError
from t3rig.work import questions
from t3rig.work.prompts import is_there, unmarked

if TYPE_CHECKING:
    from t3rig.pages.page import BoardServer

TARGETS = ("", "ready", "blocked", "done")  # "" is no column. Only t3rig uses the others.
MAX_ANSWER = 30_000  # Characters. The trackers' programs take the text as one argument.


class Given(BaseModel):
    """An answer from a page: the `id` of the question, `seen` for the version of it that was shown,
    and the text of the `choice` that was made, or none for an own answer in `text`. With a choice,
    `text` is a note."""

    id: int
    seen: str
    choice: str | None = None
    text: str = ""


def written(text: str) -> str:
    """The person's text as it can be posted: without t3rig's markers, or it could hide answers,
    and without what no program takes."""
    text = text.replace("\r\n", "\n").replace("\0", "")
    return unmarked(text.encode(errors="replace").decode()).strip()


def since_stop(comments: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """The comments since the card stopped. t3rig's own is the last thing that happened then."""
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
            except (TrackerError, TaskError) as error:
                raise failed(error) from error
            finally:
                server.refresh()  # After a failure too: the page then shows what's really there.

    def device(request: Request) -> str | None:
        """The name of the paired device that asks, if it's one."""
        if (known := request.scope.get("device")) is None:
            return None
        return server.devices.known.get(known, {}).get("name") or "another device"

    def decided(request: Request, card: Card, said: str = "") -> None:
        """The person's yes, no or text, `said`, has moved this card to Ready. `card` is as it was
        before. Trying again to go live decides nothing."""
        run = scheduler.runs.get(card.id, {})
        if "live" in run or card.state == "ready":
            return
        try:
            steps = scheduler.history.read(cards=[card.id])
            spec = (stop(scheduler, card, steps) or {}).get("kind") == "spec"
            what, about = "Start again", card.title
            if spec:
                what, about = "Approved", f"The spec: {card.title}"
            elif card.state is None:
                what = "Approved"
            elif card.state == APPROVE:
                what, about = "Sent back", f"The merge request: {card.title}"
            elif card.state == "blocked":
                what = "Go on"
            decisions.record(
                scheduler.path,
                scheduler.clock(),
                device(request),
                what="" if said else what,
                said=said,
                about=about,
                card=card.id,
                card_title=card.title,
                thread=run.get("link") or (steps[-1]["link"] if steps else None),
            )
        except TaskError as error:  # The card has moved all the same.
            server.log(f"Couldn't keep the decision about {card.ref}: {error}")

    @router.post("/api/cards/{card_id}/move")
    def move(
        request: Request,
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
            run = scheduler.runs.get(card_id, {})
            asked = scheduler.asked(card_id, run) if card.state == run.get("state") else []
            still = sum(row["open"] for row in asked)
            if to == "ready" and still and not scheduler.said(card_id):
                text = f"{card.ref} still has {many(still)} open, which moving it doesn't answer"
                raise HTTPException(409, {"text": text, "to": f"/cards/{card_id}#round"})
            if (card.state or "") != origin:
                raise HTTPException(
                    409, f"{card.ref} has moved to {names[card.state or '']} in the meantime"
                )
            scheduler.move(card, to or None)
            if to == "ready":
                decided(request, card)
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
        if now["kind"] == "questions":
            raise HTTPException(409, "Load this page again, to answer each question by itself")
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
        request: Request,
        card_id: str,
        key: Annotated[str, Body()],
        text: Annotated[str, Body()] = "",
        accept: Annotated[bool, Body()] = False,
    ) -> str:
        """What a person does in the tracker: comment, then move the card to Ready. `key` is from
        the stop that the page showed. `accept` says yes to a spec."""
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
            return failure(tracker if isinstance(error, TrackerError) else None, nothing, error)

        with fresh(card_id, failed) as card:
            kind = waiting(card, key, nothing)
            if accept != (kind == "spec"):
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
            if text and not is_there(text, since_stop(scheduler.board.comments(card_id))):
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
            decided(request, card, text)
        return f"{'Posted' if text else 'Accepted' if accept else 'Done'}: {card.ref} is in {ready}"

    def person(text: str) -> str:
        """What the person wrote, as it can be kept."""
        text = written(text)
        if len(text) > MAX_ANSWER:
            raise TaskError(f"That's {len(text):,} characters. At most {MAX_ANSWER:,} can be sent")
        return text

    @router.post("/api/questions/answers", response_class=JSONResponse)
    def answer_questions(
        request: Request, answers: Annotated[list[Given], Body(embed=True, max_length=500)]
    ) -> dict[str, Any]:
        """Keep the person's answers, each by itself, so that one that's refused holds up none.
        Takes no lock that a poll holds, and asks no service. The next poll does the rest."""
        name, sent, refused = device(request), [], []
        for given in answers:
            try:
                text, at = person(given.text), scheduler.clock()
                shown = (given.id, given.seen)
                questions.answer_as_operator(scheduler.path, *shown, given.choice, text, name, at)
                sent.append(given.id)
            except TaskError as error:
                taken = isinstance(error, questions.Taken)
                refused.append({"id": given.id, "text": str(error), "taken": taken})
        server.poll_soon()
        return {"sent": sent, "refused": refused}

    @router.post("/api/questions/{question}/objection", response_class=PlainTextResponse)
    def objection(request: Request, question: int, text: Annotated[str, Body(embed=True)]) -> str:
        """The person sees an answer of the lead's differently. The next poll posts it."""
        try:
            text = person(text)
            if not text:
                raise TaskError("Write something first")
            at = scheduler.clock()
            questions.object_to(scheduler.path, question, text, at, device(request))
        except TaskError as error:
            raise HTTPException(400, str(error)) from error
        server.poll_soon()
        return "Sent. It goes on the card, and to the lead"

    @router.post("/api/decisions/{number}/correct")
    def correct(number: int, text: Annotated[str, Body(embed=True)]) -> str:
        """What the lead wrote down, in better words. Returns the decision as the list shows it."""
        try:
            decisions.correct(scheduler.path, number, person(text))
        except TaskError as error:
            raise HTTPException(400, str(error)) from error
        server.announce()
        return server.decision_row(number)

    @router.post("/api/decisions/{number}/remove", response_class=PlainTextResponse)
    def remove(number: int) -> str:
        try:
            decisions.remove(scheduler.path, number, scheduler.clock())
        except TaskError as error:
            raise HTTPException(400, str(error)) from error
        server.announce()
        return "Removed"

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
