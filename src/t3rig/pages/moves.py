"""Writing cards, moving them, choosing their workflow and answering them from the pages, and
changing the lead's entries in "Decisions". The tracker still holds the state: each change is made
there first."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import replace
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

from t3rig.config.project import APPROVE
from t3rig.pages.snapshot import MOVING, chosen, many, stop
from t3rig.services import CODE_HOSTS, TRACKERS
from t3rig.services.boards import Card, TrackerError, by_person, card_ref, same_text
from t3rig.store import decisions
from t3rig.t3.threads import TaskError
from t3rig.work import questions
from t3rig.work.prompts import unmarked

if TYPE_CHECKING:
    from t3rig.pages.page import BoardServer

TARGETS = ("", "ready", "blocked", "done")  # "" is no column. Only t3rig uses the others.
MAX_TITLE = 255  # Characters. GitLab takes no more, and GitHub one.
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
    # The last answer to each card whose move failed, with what its page is told if it worked.
    answered: dict[str, tuple[str, str, bool, str]] = {}

    @contextmanager
    def changing(what: str, failed: Callable[[Exception], HTTPException]) -> Iterator[None]:
        """One change to the tracker. `failed` words what goes wrong."""
        with server.lock, server.changing(what):
            if server.closing:  # The lock can come late, and a stop doesn't wait for this one.
                raise HTTPException(
                    503, "Nothing was changed: t3rig is being stopped. Try again once it runs"
                )
            try:
                yield
            except (TrackerError, TaskError) as error:
                raise failed(error) from error
            finally:
                server.refresh()  # After a failure too: the page then shows what's really there.

    @contextmanager
    def fresh(
        card_id: str,
        failed: Callable[[Exception], HTTPException] = lambda error: HTTPException(502, str(error)),
    ) -> Iterator[Card]:
        """The card as the tracker has it now, for one change. The page can be out of date."""
        with changing(f"a change to {card_ref(card_id)}", failed):
            scheduler.cards = {card.id: card for card in scheduler.board.cards()}
            server.settle()
            if card_id not in scheduler.cards:
                raise HTTPException(409, f"{card_ref(card_id)} isn't on the board any more")
            card = scheduler.cards[card_id]
            if card.conflict:
                raise HTTPException(409, f"{card.ref} is {card.problem}")
            yield card

    def device(request: Request) -> str | None:
        """The name of the paired device that asks, if it's one."""
        if (known := request.scope.get("device")) is None:
            return None
        return server.devices.known.get(known, {}).get("name") or "another device"

    def decision(request: Request, card: Card, said: str) -> Callable[[], None]:
        """What keeps the decision behind this card's move to Ready: the person's yes, no or text,
        `said`. `card` is as it was before. Trying again to go live decides nothing."""
        run = scheduler.runs.get(card.id, {})
        if "live" in run or card.state == "ready":
            return lambda: None
        name, at_once = device(request), scheduler.clock()
        try:
            steps = scheduler.history.read(cards=[card.id])
            at = stop(scheduler, card, steps) or {}
            what, about = "Start again", card.title
            if at.get("kind") == "spec":
                what = "Sent back" if at["returned"] else "Approved"
                about = f"The spec: {card.title}"
            elif card.state is None:
                what = "Approved"
            elif card.state == APPROVE:
                what, about = "Sent back", f"The merge request: {card.title}"
            elif card.state == "blocked":
                what = "Go on"
        except TaskError as error:
            return lambda error=error: unkept(card, error)
        fields = dict(
            what="" if said else what,
            said=said,
            about=about,
            card=card.id,
            card_title=card.title,
            thread=run.get("link") or (steps[-1]["link"] if steps else None),
        )

        def keep() -> None:
            try:
                decisions.record(scheduler.path, at_once, name, **fields)
            except TaskError as error:
                unkept(card, error)

        return keep

    def unkept(card: Card, error: TaskError) -> None:  # The card has moved all the same.
        server.log(f"Couldn't keep the decision about {card.ref}: {error}")

    def to_ready(request: Request, card: Card, before: Card | None = None, said: str = "") -> None:
        """Move the card to Ready, and keep the person's decision. `before` is the card before any
        other change for it. If the tracker fails, the move may have worked all the same."""
        before = before or card
        keep = decision(request, before, said)
        try:
            scheduler.move(card, "ready")
        except TrackerError:
            there = None
            with suppress(TrackerError):
                there = {x.id: x for x in scheduler.board.cards()}.get(card.id)
            if there is None or there.state != "ready":
                server.unsure[card.id] = keep  # The next look at the board tells.
                raise
            scheduler.cards[card.id] = there
        keep()

    def relabel(card: Card, choice: str) -> Card:
        """Give the card this label for its workflow, or none, in place of those it has."""
        now = chosen(card)
        add = choice if choice not in now else ""
        old = sorted(now - {choice})  # Usually one, but people can put several on a card.
        for label in old or ([None] if add else []):
            scheduler.board.update(card, add=add or None, remove=label)
            add = ""
        card = replace(card, labels=card.labels - now | ({choice} if choice else set()))
        scheduler.cards[card.id] = card
        return card

    def check_length(text: str, what: str = "posted") -> None:
        if len(text) > MAX_ANSWER:
            raise HTTPException(
                400, f"That's {len(text):,} characters. At most {MAX_ANSWER:,} can be {what}"
            )

    @router.post("/api/cards", response_class=JSONResponse)
    def create(
        request: Request,
        title: Annotated[str, Body()],
        text: Annotated[str, Body()] = "",
        choice: Annotated[str, Body()] = "",
        to: Annotated[str, Body()] = "",
    ) -> dict[str, str]:
        """A new card, or the open one with the same title and text: nobody can always tell whether
        an earlier try worked. `to` is "ready" for the person's yes, or "". `problem` has what the
        person should know besides."""
        title, text = " ".join(written(title).split()), written(text)
        if not title:
            raise HTTPException(400, "Give it a title first")
        if len(title) > MAX_TITLE:
            raise HTTPException(400, f"The title can have at most {MAX_TITLE} characters")
        check_length(text, "sent")
        if to not in ("", "ready"):
            raise HTTPException(400, "A new card starts in Ready or in no column")
        if choice and choice not in scheduler.project.selectors:
            raise HTTPException(400, "This project has no such workflow")
        if to:
            try:
                scheduler.project.select(frozenset({choice} if choice else ()))
            except TaskError as error:
                raise HTTPException(
                    400, "Choose a workflow: this project has no default one"
                ) from error
        tracker = TRACKERS[scheduler.project.tracker.kind].name

        def failed(error: Exception) -> HTTPException:
            then = "The card may not have been created. Your text is still here."
            then += " Try again: it's never created twice."
            return failure(tracker if isinstance(error, TrackerError) else None, then, error)

        with changing("a new card", failed):
            card = scheduler.board.create(title, text, choice or None)
            made = {"id": card.id, "ref": card.ref, "problem": ""}
            if card.id in scheduler.cards:
                made["problem"] = "No new card was made: this one has the same title and text"
            scheduler.cards[card.id] = card
            if card.state or card.conflict or card.id in scheduler.runs:
                return made  # Found, and it has gone on since the try that made it.
            try:
                card = relabel(card, choice)
                if to:
                    to_ready(request, card)
            except TrackerError as error:
                ready = scheduler.project.tracker.states["ready"]
                lacks = f"couldn't be moved to {ready}" if to else "may have another workflow"
                made["problem"] = f"It's created, but it {lacks}. The error: {error}"
        return made

    @router.post("/api/cards/{card_id}/move")
    def move(
        request: Request,
        card_id: str,
        origin: Annotated[str, Body(alias="from")],
        to: Annotated[str, Body()],
        approve: Annotated[bool, Body()] = False,
    ) -> str:
        """`approve`: the page offered this move as the yes to a spec."""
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
            if approve:
                steps = scheduler.history.read(cards=[card_id])
                approvable(card, stop(scheduler, card, steps) or {})
            if to == "ready":
                to_ready(request, card)
            else:
                scheduler.move(card, to or None)
        return server.fragment("board")

    def approvable(card: Card, at: dict[str, Any]) -> None:
        """Refuse the yes to a spec that isn't there, or that goes back to its author."""
        if at.get("kind") != "spec":
            raise HTTPException(409, f"{card.ref} has no spec to approve any more")
        if at["returned"]:
            raise HTTPException(
                409,
                f"{card.ref} has the label {at['workflow']}, which sends it back to the spec's "
                "author, so it can't be approved. Give it the next workflow's label first",
            )

    def waiting(card: Card, key: str, then: str) -> dict[str, Any]:
        """The stop that the page showed, if the card still waits there. `then` is what to say if
        the code host fails."""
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
        return now

    @router.post("/api/cards/{card_id}/answer", response_class=PlainTextResponse)
    def answer(
        request: Request,
        card_id: str,
        key: Annotated[str, Body()],
        text: Annotated[str, Body()] = "",
        accept: Annotated[bool, Body()] = False,
    ) -> str:
        """What a person does in the tracker: comment, then move the card to Ready. `key` is from
        the stop that the page showed. `accept` says yes to a spec. With a text, a spec goes back
        to its author, whose label the card gets first: until it has moved, nothing can build it."""
        text = written(text)
        check_length(text)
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

        asked = (key, text, accept)
        with fresh(card_id, failed) as card:
            if card.state in MOVING and answered.get(card_id, ())[:3] == asked:
                return answered[card_id][3]  # An earlier try did it, without hearing so.
            at, before = waiting(card, key, nothing), card
            kind = at["kind"]
            if accept and kind != "spec":
                raise HTTPException(400, f"{card.ref} has no recommended answers to accept")
            if accept and text:
                raise HTTPException(400, "Approving doesn't send your text")
            if accept:
                approvable(card, at)
            elif not text and kind != "live":
                raise HTTPException(400, "Write something first")
            elif kind == "spec":
                if at["workflow"] not in scheduler.project.selectors:
                    raise HTTPException(
                        409, f"{at['workflow']}, which wrote this spec, is gone from tasks.yaml"
                    )
                card = relabel(card, at["workflow"])
            stored = scheduler.board.stored(text)
            if text and not any(
                same_text(body, stored) for _, body in since_stop(scheduler.board.comments(card_id))
            ):
                try:
                    scheduler.board.comment(card_id, text)
                except TrackerError as error:
                    then = f"This may not have been posted, and {card.ref} wasn't moved.{kept}"
                    then += " Try again: it's never posted twice."
                    raise failure(tracker, then, error) from error
            ready = scheduler.project.tracker.states["ready"]
            done = "Posted" if text else "Accepted" if accept else "Done"
            done = f"{done}: {card.ref} is in {ready}"
            if kind == "spec" and text:
                done = f"Sent: {card.ref} is in {ready}, for the spec’s author"
            elif kind == "approve":
                done = f"Sent: {card.ref} goes on"
            answered.pop(card_id, None)
            try:
                to_ready(request, card, before, text)
            except TrackerError as error:
                answered[card_id] = (*asked, done)
                posted = f"Your comment is on {card.ref}, but it" if text else card.ref
                again = "Try again: it isn't posted twice." if text else "Try again."
                then = f"{posted} couldn't be moved to {ready}.{kept} {again}"
                raise failure(tracker, then, error) from error
        return done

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
            relabel(card, choice)
        return server.fragment("board")

    return router
