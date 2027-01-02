"""The Settings page and the ones behind it: a role, a workflow, the tags, and what isn't in git
yet. What they save is decided in settings.py."""

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from t3rig.config import settings
from t3rig.config.project import LOWEST, Project, SettingError, Workflow
from t3rig.config.tasks_file import Entry
from t3rig.services import TRACKERS
from t3rig.services.boards import TrackerError
from t3rig.t3.mcp import ACCESS_LEVELS, read_sign_in
from t3rig.t3.threads import TaskError

if TYPE_CHECKING:
    from t3rig.pages.page import BoardServer

LABELS = {  # What the pages call each setting.
    "max_parallel": "Cards worked on at once",
    "wake_lead_minutes": "Wake the lead after this many quiet minutes",
    "default_workflow": "Workflow of cards without a tag",
    "theme": "Theme",
    "main_color": "Main colour",
    "light_or_dark": "Light or dark",
    "board_layout": "Board",
    "text_size": "Text size",
    "provider": "Provider",
    "model": "Model",
    "effort": "Effort",
    "mode": "May do",
    "returns_to": "Sends work back to",
    "talks": "Asks questions",
    "comments": "Reads the card's comments",
    "writes_spec": "Writes the card's description",
    "waits": "Can wait for other cards",
    "instructions": "Instructions",
    "steps": "Steps",
    "reviews": "Review rounds",
    "then": "After your yes",
}
LOOKS = {  # What the values of the look are called.
    "theme": {
        "harbour": "Harbour, navy",
        "pine": "Pine, green",
        "plum": "Plum, purple",
        "graphite": "Graphite, grey",
        "clay": "Clay, brown",
        "rosewood": "Rosewood, wine red",
        "onyx": "Onyx, near-black",
    },
    "light_or_dark": {"device": "as the device is set", "light": "light", "dark": "dark"},
    "board_layout": {"row": "all columns in a row", "band": "what needs you on top"},
    "text_size": {"normal": "normal", "large": "large", "larger": "larger"},
}
PROVIDERS = {
    "claude-code": ("Claude Code", "Claude does the work, in T3."),
    "codex": ("Codex", "Codex does the work, in T3."),
}
MODES = {
    "approval-required": "Anything that changes something waits for you in T3.",
    "auto-accept-edits": "It edits files by itself. Other commands can wait for you in T3.",
    "auto": "It works on its own, with T3's own checks.",
    "full-access": "It runs anything, without a check.",
}
FLAGS = {  # What each one says when it's yes and no, and in the line of "More".
    "talks": (
        "It may end its turn with questions, and goes on once they're answered.",
        "It never waits for an answer in the middle of its work.",
        "asks questions",
    ),
    "comments": (
        "It's given the card's comments, by people with access.",
        "It isn't given the card's comments.",
        "doesn't read the card's comments",
    ),
    "writes_spec": (
        "Its reply replaces the card's description. The original text stays below.",
        "Its reply is posted as a comment.",
        "writes the card's description",
    ),
    "waits": (
        "It can pause until other cards are done.",
        "It can't pause for other cards.",
        "can wait for other cards",
    ),
}
Named = Annotated[str, Body()]
Changes = Annotated[dict[str, Any], Body()]
Seen = Annotated[dict[str, Any] | None, Body()]  # The values in tasks.yaml that a page showed.
Agreed = Annotated[str, Body()]  # A person's yes: the `agreed` of an answer 409.


def tags(server: "BoardServer") -> dict[str, Any]:
    """Each role's and workflow's label in the tracker, and the ones that nothing uses. Asks the
    tracker, so it can take a while."""
    scheduler = server.scheduler
    project = scheduler.project
    labels, error = {}, ""
    try:
        with server.at_work("the tags"):
            labels = {label.name: label for label in scheduler.board.labels()}
    except TrackerError as caught:
        error = str(caught)
    folded = {name.casefold(): label for name, label in labels.items()}
    wanted = [(settings.tag_of(kind, name), kind, name) for kind, name in settings.ours(project)]
    used = {tag.casefold() for tag, _, _ in wanted}
    cards = list(scheduler.cards.values())
    rows = [
        {
            "tag": tag,
            "kind": kind,
            "name": name,
            "does": line(project, project.workflows[name]) if kind == "workflows" else "",
            "label": folded.get(tag.casefold()),
            "cards": sum(tag in card.labels for card in cards),
            "problem": server.tag_problems.get(tag, ""),
        }
        for tag, kind, name in wanted
    ]
    return {
        "error": error,
        "rows": sorted(rows, key=lambda row: (row["kind"] != "workflows", row["name"])),
        "unused": [
            {"label": label, "cards": sum(name in card.labels for card in cards)}
            for name, label in labels.items()
            if name.startswith(("workflow::", "task::")) and name.casefold() not in used
        ],
    }


def line(project: Project, flow: Workflow) -> str:
    """A workflow's steps on one line. `*` marks a check."""
    steps = [f"{x}{'*' if project.tasks[x].returns_to else ''}" for x in flow.steps]
    return " → ".join(steps) + (f" => your yes, then {flow.then}" if flow.then else "")


def asks(role: str, mode: str) -> str:
    """What to confirm before a role is allowed more."""
    return f"{role or 'This role'} may then do more. {mode}: {MODES[mode]} Allow it?"


def view(server: "BoardServer", raises: bool) -> dict[str, Any]:
    """What every one of these pages has. `raises` says whether this browser may raise a mode."""
    found = settings.view(server.scheduler)
    changes, level = found["changes"], ACCESS_LEVELS.index

    def ask(name: str, value: Any) -> str:
        """What to confirm before this setting gets this value, or nothing."""
        kind, _, key = name.rpartition(".")
        now = found["settings"].get(name)
        if key != "mode" or not now or value not in MODES:
            return ""
        lowest = min(level(x) for x in (now["value"], now["file"]) if x in MODES)
        return asks(kind.removeprefix("tasks."), value) if level(value) > lowest else ""

    return found | {
        "ask": lambda: ask,  # `page` calls a function that it's given, and the template needs one.
        "raises": raises,
        "uncommitted": sum(len(x) for x in changes.values()) if changes else 0,
        "tracker": TRACKERS[server.scheduler.project.tracker.kind].name,
        "labels": LABELS,
        "tag_problems": server.tag_problems,
    }


def role_page(server: "BoardServer", raises: bool, name: str, copy: str = "") -> str:
    """A role's page, or with an empty name the one for a new role."""
    found = view(server, raises)
    tasks: dict[str, Any] = found["tasks"]
    source = name or copy
    if source and source not in tasks:
        raise HTTPException(404, f"There's no role {source}. It may have been removed")
    shown = {key: None for key in settings.ROLE_FIELDS} | {
        "provider": next(iter(tasks.values())).provider,
        "mode": LOWEST,
        **{key: key == "comments" for key in FLAGS},
    }
    if source:
        shown = {key: getattr(tasks[source], key) for key in settings.ROLE_FIELDS}
    lowest = LOWEST
    if source:
        there = found["settings"][f"tasks.{source}.mode"]["file"] or shown["mode"]
        lowest = min(shown["mode"], there, key=ACCESS_LEVELS.index)
    return server.page(
        "settings",
        "role",
        **found,
        role=name,
        copy=copy,
        shown=shown,
        skills=[str(path) for path in tasks[source].skills] if source else [],
        used_in=[x for x, flow in found["workflows"].items() if name in flow.steps],
        providers=PROVIDERS,
        modes={
            mode: (
                hint,
                asks(name, mode) if ACCESS_LEVELS.index(mode) > ACCESS_LEVELS.index(lowest) else "",
            )
            for mode, hint in MODES.items()
        },
        flags=FLAGS,
    )


def workflow_page(server: "BoardServer", raises: bool, name: str, copy: str = "") -> str:
    found = view(server, raises)
    flows: dict[str, Workflow] = found["workflows"]
    source = name or copy
    if source and source not in flows:
        raise HTTPException(404, f"There's no workflow {source}. It may have been removed")
    flow = flows[source] if source else None
    return server.page(
        "settings",
        "workflow",
        **found,
        flow=name,
        copy=copy,
        steps=list(flow.steps) if flow else [],
        reviews=flow.reviews if flow else settings.USUAL_REVIEWS,
        then=flow.then if flow else None,
        returns={x: task.returns_to for x, task in found["tasks"].items()},
        diagram={
            "flow": name,
            "flows": {x: other.steps for x, other in flows.items()},
            "roles": [
                {"name": x, "talks": task.talks, "waits": task.waits}
                for x, task in found["tasks"].items()
            ],
        },
    )


def pages(server: "BoardServer") -> APIRouter:
    router = APIRouter()

    def raises(request: Request) -> bool:
        """Only the computer t3rig runs on may allow a role more, never a paired device."""
        return request.scope.get("device") is None

    @router.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request) -> str:
        shown = {"devices": server.devices.listed(), "network": server.network, "looks": LOOKS}
        found = view(server, raises(request))
        lines = {name: line(server.scheduler.project, x) for name, x in found["workflows"].items()}
        return server.page("settings", **found, **shown, lines=lines, sign_in=read_sign_in())

    @router.get("/settings/role", response_class=HTMLResponse)
    def role(request: Request, name: str) -> str:
        return role_page(server, raises(request), name)

    @router.get("/settings/role/new", response_class=HTMLResponse)
    def new_role(request: Request, copy: str = "") -> str:
        return role_page(server, raises(request), "", copy)

    @router.get("/settings/workflow", response_class=HTMLResponse)
    def workflow(request: Request, name: str) -> str:
        return workflow_page(server, raises(request), name)

    @router.get("/settings/workflow/new", response_class=HTMLResponse)
    def new_workflow(request: Request, copy: str = "") -> str:
        return workflow_page(server, raises(request), "", copy)

    @router.get("/settings/changes", response_class=HTMLResponse)
    def changes(request: Request) -> str:
        return server.page("settings", "changes", **view(server, raises(request)))

    @router.get("/settings/tags", response_class=HTMLResponse)
    def tags_page(request: Request) -> str:
        return server.page("settings", "tags", **view(server, raises(request)))

    @router.get("/settings/tags/list", response_class=HTMLResponse)
    def tags_list() -> str:
        name = TRACKERS[server.scheduler.project.tracker.kind].name
        found = tags(server)
        return server.templates.get_template("settings/_tags.html").render(**found, tracker=name)

    def saved(
        action: Callable[..., None], *what: Any, **more: Any
    ) -> dict[str, Any] | JSONResponse:
        """Change tasks.yaml. Takes no lock that a poll holds, so it works at once, or within
        seconds while the main folder is being updated."""
        try:
            with server.changing("saving the settings"):
                action(server.scheduler, *what, **more)
        except settings.AskError as error:
            about = {"asks": error.asks, "agreed": error.agreed, "field": error.setting}
            return JSONResponse({"detail": str(error)} | about, 409)
        except TaskError as error:
            about = {"field": error.setting} if isinstance(error, SettingError) else {}
            if isinstance(error, settings.ChangedError):
                about["now"] = error.now
            return JSONResponse({"detail": str(error)} | about, 400)
        server.poll_soon()
        return {"saved": True}

    def with_tag(answer: Any, entry: Entry) -> Any:
        """Give a new role or workflow its label. It's saved, whether that works or not."""
        if isinstance(answer, dict):
            make_tag(settings.tag_of(*entry))
        return answer

    def make_tag(tag: str) -> str:
        """Returns why it didn't work, which the pages show until it does."""
        try:
            with server.changing(f"the tag {tag}"):
                server.scheduler.board.create_label(tag)
        except TrackerError as error:
            server.tag_problems[tag] = str(error)
        else:
            server.tag_problems.pop(tag, None)
        return server.tag_problems.get(tag, "")

    @router.post("/api/settings")
    def change_settings(
        request: Request,
        changes: Changes,
        seen: Seen = None,
        agreed: Agreed = "",
        diagram: Annotated[bool, Body()] = False,
    ) -> Any:
        return saved(settings.change, changes, seen, raises(request), agreed, diagram)

    @router.post("/api/settings/back")
    def go_back(request: Request, setting: Named, seen: Seen = None, agreed: Agreed = "") -> Any:
        return saved(settings.go_back, setting, seen, raises(request), agreed)

    @router.post("/api/settings/create")
    def create(
        request: Request,
        kind: Named,
        name: Named,
        fields: Changes,
        like: Annotated[str | None, Body()] = None,
    ) -> Any:
        entry = kind_of(kind), name.strip()
        more = {"copy": like, "raises": raises(request)}
        answer = saved(settings.create, *entry, fields, **more)
        if isinstance(answer, dict):
            answer |= {"address": f"/settings/{kind}?{urlencode({'name': name.strip()})}"}
        return with_tag(answer, entry)

    @router.post("/api/settings/remove")
    def remove(kind: Named, name: Named, version: Named = "", agreed: Agreed = "") -> Any:
        return saved(settings.remove, kind_of(kind), name, version, agreed)

    @router.post("/api/settings/restore")
    def bring_back(request: Request, kind: Named, name: Named, agreed: Agreed = "") -> Any:
        entry = kind_of(kind), name
        return with_tag(saved(settings.bring_back, *entry, raises(request), agreed), entry)

    @router.post("/api/settings/tags/create")
    def create_tag(tag: Annotated[str, Body(embed=True)]) -> Any:
        if tag not in {settings.tag_of(*x) for x in settings.ours(server.scheduler.project)}:
            raise HTTPException(400, f"{tag} isn't a role's or a workflow's tag")
        if problem := make_tag(tag):
            raise HTTPException(502, problem)
        return {"saved": True}

    @router.post("/api/settings/tags")
    def change_tag(tag: Named, color: Named, description: Named) -> Any:
        if not tag.startswith(("workflow::", "task::")):
            raise HTTPException(400, f"{tag} isn't a tag of t3rig")
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            return JSONResponse({"detail": "Give a color such as #1f75cb", "field": "color"}, 400)
        try:
            with server.changing(f"the tag {tag}"):
                server.scheduler.board.change_label(tag, color.lower(), description.strip())
        except TrackerError as error:
            raise HTTPException(502, str(error)) from error
        return {"saved": True}

    return router


def kind_of(kind: str) -> str:
    for ours, shown in settings.KINDS.items():
        if shown == kind:
            return ours
    raise HTTPException(400, "It's either a role or a workflow")
