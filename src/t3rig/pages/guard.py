"""Who may use t3rig's pages: this computer, and paired devices at the network address. It stands
before the whole app, so an address that's added later is guarded too."""

import asyncio
import json
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

from starlette.datastructures import MutableHeaders
from starlette.requests import ClientDisconnect, Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from t3rig.pages.devices import UNUSED_SECONDS, Devices, describe
from t3rig.store.state import database

HOST = "127.0.0.1"
LOCAL = (HOST, "::1")  # Only this computer reaches these.
LOCAL_NAMES = (HOST, "localhost", "[::1]")
PAIR = "/api/pair"
OPEN = tuple(  # All that the page for the code loads.
    f"/static/{name}" for name in ("themes.css", "page.css", "figtree.woff2", "pair.js")
)
READS = ("GET", "HEAD")
MAX_BODY = 1000  # Bytes, for a code.
BODY_SECONDS = 10  # For all of it, as anyone on the network can send one.


def cookie_name(state: Path) -> str:
    """Of its own for each project, since a browser sends cookies to every port of an address. It
    stays when the project's tracker changes, so that paired devices do."""
    with database(state) as db:
        former = db.execute("SELECT name FROM former_state").fetchone()
    return f"t3rig-{former[0] if former else state.stem}"


class Guard:
    """`host` is the network address, as a browser writes it, and `code_page` what's shown there
    without pairing. `opened` notes a request while it's open: its method and path,
    and its address here."""

    def __init__(
        self,
        app: ASGIApp,
        devices: Devices,
        cookie: str,
        code_page: Callable[[], str],
        host: str | None,
        opened: Callable[..., AbstractContextManager[None]],
    ) -> None:
        self.opened = opened
        self.app, self.devices, self.cookie, self.code_page = app, devices, cookie, code_page
        self.names = [f"[{host}]" if ":" in host else host] if host else []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
        elif scope["type"] != "http":  # The pages have no web sockets.
            await send({"type": "websocket.close"})
        else:
            path = scope.get("raw_path", b"").decode("ascii", "replace")  # Escaped, so one line.
            with self.opened(f"{scope['method']} {path[:100]}", at=scope.get("server")):
                await self.answer(scope, receive, send)

    async def answer(self, scope: Scope, receive: Receive, send: Send) -> None:
        # The socket's own address: a header can change the client's, but not this one.
        local = (scope.get("server") or ("",))[0] in LOCAL
        request = Request(scope, receive)
        answer = self.refuse(request, local)
        if answer is None and not local:
            answer = await self.at_the_network_address(request, send)
        elif answer is None:
            await self.app(scope, receive, send)
        if answer is not None:
            await answer(scope, receive, send)

    def refuse(self, request: Request, local: bool) -> Response | None:
        """What another website's page could send, from a browser that may use t3rig."""
        # Each address has its own names. A name of the network address could be pointed at
        # 127.0.0.1, where nobody has to pair.
        hosts = [x.lower() for x in request.headers.getlist("host")]
        names = LOCAL_NAMES if local else self.names
        if len(hosts) != 1 or re.sub(r":\d*$", "", hosts[0]) not in names:
            return PlainTextResponse("Invalid host header", 400)
        if any(x.lower() != f"http://{hosts[0]}" for x in request.headers.getlist("origin")):
            return JSONResponse({"detail": "Another website can't use t3rig"}, 403)
        # Another website can't send this header without asking first.
        if request.method not in READS and request.headers.get("x-t3rig") != "1":
            return JSONResponse({"detail": "Only t3rig's own pages can change things"}, 403)
        return None

    async def at_the_network_address(self, request: Request, send: Send) -> Response | None:
        """The answer, or None if the app has given it."""
        token = request.cookies.get(self.cookie, "")
        device = self.devices.find(token)
        paired = await asyncio.to_thread(self.devices.use, device)
        path = request.scope["path"]
        if path == PAIR and request.method == "POST":
            return await self.pair(request)
        if path == PAIR and paired:  # A link from another website comes without the cookie.
            return Response(status_code=204, headers={"Cache-Control": "no-store"})
        if paired:

            async def renewing(message: Message) -> None:
                if message["type"] == "http.response.start":
                    headers = MutableHeaders(scope=message)
                    if not path.startswith("/static/"):
                        headers["Cache-Control"] = "no-store"
                    self.set_cookie(headers, token)
                await send(message)

            request.scope["device"] = device
            await self.app(request.scope, request.receive, renewing)
            return None
        if path in OPEN and request.method in READS:
            await self.app(request.scope, request.receive, send)
            return None
        return HTMLResponse(self.code_page(), 401, headers={"Cache-Control": "no-store"})

    def set_cookie(self, headers: MutableHeaders, token: str) -> None:
        answer = Response()
        answer.set_cookie(
            self.cookie, token, max_age=UNUSED_SECONDS, httponly=True, samesite="strict"
        )
        headers.append("set-cookie", answer.headers["set-cookie"])

    async def pair(self, request: Request) -> Response | None:
        """Its errors never repeat what was sent: that can be the code with a typing error."""
        body = b""
        try:
            async with asyncio.timeout(BODY_SECONDS):
                async for part in request.stream():
                    body += part
                    if len(body) > MAX_BODY:
                        break
        except (ClientDisconnect, TimeoutError):
            return Response(status_code=400, headers={"Connection": "close"})
        try:
            code = json.loads(body)["code"]
        except (ValueError, LookupError, TypeError):
            code = None
        if not isinstance(code, str) or not code.strip() or len(body) > MAX_BODY:
            return JSONResponse({"detail": "Enter the code that t3rig pair shows"}, 400)
        name = describe(request.headers.get("user-agent", ""))
        token = await asyncio.to_thread(self.devices.pair, code, name)
        if token is None:
            detail = "That isn't the code, or it has ended. t3rig pair makes a new one"
            return JSONResponse({"detail": detail}, 403)
        answer = Response(status_code=204, headers={"Cache-Control": "no-store"})
        self.set_cookie(answer.headers, token)
        return answer
