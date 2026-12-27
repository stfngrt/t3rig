"""Moving cards and choosing their workflow from the board page. The tracker still holds the state:
each change is made there first."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import HTMLResponse

from t3rig.boards import Card, TrackerError, card_ref

if TYPE_CHECKING:
    from t3rig.page import BoardServer

TARGETS = ("", "ready", "blocked", "done")  # "" is no column. Only t3rig uses the others.


def moves(server: "BoardServer", guard: Callable[..., None]) -> APIRouter:
    router = APIRouter(dependencies=[Depends(guard)], default_response_class=HTMLResponse)
    scheduler = server.scheduler

    @contextmanager
    def fresh(card_id: str) -> Iterator[Card]:
        """The card as the tracker has it now, for one change. The page can be out of date."""
        with server.lock:
            try:
                scheduler.cards = {card.id: card for card in scheduler.board.cards()}
                if card_id not in scheduler.cards:
                    raise HTTPException(409, f"{card_ref(card_id)} isn't on the board any more")
                card = scheduler.cards[card_id]
                if card.conflict:
                    raise HTTPException(409, f"{card.ref} is {card.problem}")
                yield card
            except TrackerError as error:
                raise HTTPException(502, str(error)) from error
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
