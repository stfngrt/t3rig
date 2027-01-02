"""The addresses of the pages, and what each answers. Those that change cards are in moves.py, and
those of the settings in settings_pages.py."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import sha256
from mimetypes import guess_type
from pathlib import Path
from time import monotonic
from typing import Annotated, Any

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response, StreamingResponse
from starlette.types import Receive, Scope, Send

from t3rig.pages import done
from t3rig.pages.guard import Guard, cookie_name
from t3rig.pages.moves import moves
from t3rig.pages.page import FRAGMENTS, BoardServer, address
from t3rig.pages.settings_pages import pages
from t3rig.t3.t3 import T3Error

STREAM_SECONDS = 24 * 60 * 60  # Then a paired device connects again, which renews its cookie.
# The last row that's shown, as `done.py` names it.
AfterCard = Annotated[str, Query(pattern=r"^(\S+ \S+)?$")]
AfterDecision = Annotated[str, Query(pattern=r"^(\S+ \d+)?$")]
AfterRequest = Annotated[str, Query(pattern=r"^(\S* \S* \S+)?$")]
Shown = Annotated[int, Query(ge=1)]  # How many rows a list's part has.


class KeptFiles:
    """The files that the pages load, as they were when t3rig started, like the templates. Their
    addresses don't have the folders, so each name is there only once."""

    def __init__(self, folder: Path):
        self.files = {path.name: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
        self.tags = {
            name: f'"{sha256(file).hexdigest()[:32]}"' for name, file in self.files.items()
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        name = request.url.path.removeprefix("/static/")
        response = PlainTextResponse("Not Found", 404)
        if request.method not in ("GET", "HEAD"):
            response = PlainTextResponse("Method Not Allowed", 405)
        elif name in self.files:
            headers = {"ETag": self.tags[name], "Cache-Control": "no-cache"}
            if self.tags[name] in request.headers.get("if-none-match", ""):
                response = Response(status_code=304, headers=headers)
            else:
                kind = guess_type(name)[0] or "text/plain"
                response = Response(self.files[name], media_type=kind, headers=headers)
        await response(scope, receive, send)


def create_app(server: BoardServer, host: str | None = None) -> FastAPI:
    """`host` is the network address, where only paired devices see and change anything."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        server.loop = asyncio.get_running_loop()
        loops = [
            server.run(),
            server.keep_filling(),
            server.watch_answers(),
            *([server.watch()] if server.merging else []),
        ]
        tasks = [asyncio.create_task(loop) for loop in loops]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(title="t3rig", lifespan=lifespan)
    app.add_middleware(
        Guard,
        devices=server.devices,
        cookie=cookie_name(server.scheduler.path),
        code_page=server.templates.get_template("pair/pair.html").render,
        host=host,
        opened=server.at_work,
    )
    app.mount("/static", KeptFiles(Path(__file__).parent / "static"), name="static")

    @app.get("/", response_class=HTMLResponse)
    @app.get("/paper/{day}", response_class=HTMLResponse)
    @app.get("/paper/{day}/{place}", response_class=HTMLResponse)
    def front_page(day: str | None = None, place: int = 0) -> str:
        html = server.paper(day, place)
        if html is None:
            raise HTTPException(404, "There's no such paper")
        return html

    @app.get("/board", response_class=HTMLResponse)
    def board_page() -> str:
        project = server.scheduler.project
        about = {"parallel": project.parallel, "choices": project.selectors}
        return server.page("board", ready=project.tracker.states["ready"], **about)

    @app.get("/cards/{card_id}", response_class=HTMLResponse)
    def card_page(card_id: str) -> HTMLResponse:
        html = server.card(card_id)
        return HTMLResponse(html or server.no_card(card_id), 200 if html else 404)

    @app.get("/cards/{card_id}/comments", response_class=HTMLResponse)
    def card_comments(card_id: str) -> str:
        html = server.comments(card_id)
        if html is None:
            raise HTTPException(404, "This card isn't on the board")
        return html

    @app.get("/needs", response_class=HTMLResponse)
    def needs_page() -> str:
        return server.page("needs")

    if server.merging:

        @app.get("/merge-requests", response_class=HTMLResponse)
        def merge_requests_page(card: str = "", shown: Shown = done.PART) -> str:
            return server.page(
                "merges", found=lambda: server.ended_requests(card=card, shown=shown)
            )

        @app.get("/merge-requests/list", response_class=HTMLResponse)
        def merge_requests_list(
            card: str = "", after: AfterRequest = "", shown: Shown = done.PART
        ) -> HTMLResponse:
            found = server.ended_requests(card=card, after=after, shown=shown)
            return listed("merges/_ended.html", found, "/merge-requests", card=card)

    def listed(template: str, found: dict[str, Any], path: str, **asked: str) -> HTMLResponse:
        """A part of a list. The page's address then is that of the list as it's shown."""
        now_at = address(path, **asked, shown=max(found["end"], done.PART))
        # Never kept by the browser: "Back" would show a part in place of the page.
        headers = {"HX-Replace-Url": now_at, "Cache-Control": "no-store"}
        return HTMLResponse(server.rows(template, found), headers=headers)

    @app.get("/done", response_class=HTMLResponse)
    def done_page(q: str = "", workflow: str = "", how: str = "", shown: Shown = done.PART) -> str:
        asked = {"q": q, "workflow": workflow, "how": how, "shown": shown}
        return server.page("done", found=lambda: server.done(**asked))

    @app.get("/done/list", response_class=HTMLResponse)
    def done_list(
        q: str = "",
        workflow: str = "",
        how: str = "",
        after: AfterCard = "",
        shown: Shown = done.PART,
    ) -> HTMLResponse:
        found = server.done(q=q, workflow=workflow, how=how, after=after, shown=shown)
        return listed("done/_done.html", found, "/done", q=found["q"], workflow=workflow, how=how)

    @app.get("/decisions", response_class=HTMLResponse)
    def decisions_page(q: str = "", by: str = "", shown: Shown = done.PART) -> str:
        return server.page("decisions", found=lambda: server.decisions(q=q, by=by, shown=shown))

    @app.get("/decisions/list", response_class=HTMLResponse)
    def decisions_list(
        q: str = "", by: str = "", after: AfterDecision = "", shown: Shown = done.PART
    ) -> HTMLResponse:
        found = server.decisions(q=q, by=by, after=after, shown=shown)
        return listed("decisions/_decisions.html", found, "/decisions", q=found["q"], by=by)

    @app.get("/decisions/{number}", response_class=HTMLResponse)
    def decision_page(number: int) -> HTMLResponse:
        html, there = server.decision(number)
        return HTMLResponse(html, 200 if there else 404)

    @app.get("/archive", response_class=HTMLResponse)
    def archive(q: str = "") -> str:
        return server.archive(q.strip())

    @app.post("/api/paper", status_code=202)
    def write_paper() -> dict[str, bool]:
        return {"started": server.start_paper()}

    @app.post("/api/paper/schedule")
    def schedule(at: Annotated[str, Body(embed=True)]) -> dict[str, str]:
        try:
            server.schedule(at)
        except ValueError as error:
            raise HTTPException(400, "Give a time such as 07:00") from error
        return {"at": server.every}

    @app.post("/api/pause")
    def pause_t3rig() -> dict[str, Any]:
        server.pause()
        return {"paused": server.shown()[1]}

    @app.post("/api/resume")
    def resume_t3rig() -> dict[str, Any]:
        server.resume()
        return {"paused": server.shown()[1]}

    @app.post("/api/sign-in/renew", response_class=PlainTextResponse)
    def renew_sign_in(key: Annotated[str, Body(embed=True)]) -> str:
        """The key is the sign-in that the page showed. A level that a request names is ignored."""
        try:
            return server.renew(key)
        except T3Error as error:
            raise HTTPException(502, str(error)) from error

    @app.post("/api/devices/remove")
    def remove_device(id: Annotated[int, Body(embed=True)]) -> dict[str, bool]:
        server.devices.remove(id)
        server.announce()  # Its streams then see that they've ended.
        return {"removed": True}

    app.include_router(moves(server))
    app.include_router(pages(server))

    @app.get("/fragments/{name}", response_class=HTMLResponse)
    def fragment(name: str) -> str:
        if name not in FRAGMENTS:
            raise HTTPException(404)
        return server.fragment(name)

    @app.get("/api/board")
    def board() -> dict[str, Any]:
        board, paused = server.shown()
        if server.merging:
            board["merge_requests"]["error"] = server.listing_error
        return board | {"checked": server.checked, "error": server.error, "paused": paused}

    @app.get("/api/stream")
    def stream(request: Request, card: str | None = None, panel: bool = False) -> StreamingResponse:
        device, began = request.scope.get("device"), monotonic()

        async def ended() -> bool:
            if device is not None:  # An open page counts as use.
                if monotonic() - began > STREAM_SECONDS:
                    return True
                if not await asyncio.to_thread(server.devices.use, device):
                    return True
            return await request.is_disconnected()

        return StreamingResponse(
            server.stream(ended, card, panel),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    return app
