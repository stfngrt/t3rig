"""The services t3rig works with, by their `kind` in `tasks.yaml`. Each has a file here, written
against the contracts in `t3rig.boards`. One that holds cards and code is in both lists."""

from collections.abc import Callable

from t3rig.boards import Board, BoardConfig, Merging, Service
from t3rig.services import github, gitlab

TRACKERS: dict[str, Service[Board]] = {"gitlab": gitlab.SERVICE, "github": github.SERVICE}
CODE_HOSTS: dict[str, Service[Merging]] = {"gitlab": gitlab.SERVICE, "github": github.SERVICE}


def default_host(kind: str) -> str:
    """The address of this kind of service, if the settings name no `host`."""
    return (TRACKERS.get(kind) or CODE_HOSTS[kind]).host


def uploads(
    tracker: BoardConfig, code: BoardConfig | None
) -> tuple[tuple[str, Callable[[str], bool]], ...]:
    """The hosts whose uploaded pictures the pages show, each with what tells an upload's path."""
    found = [(TRACKERS[tracker.kind], tracker)] + ([(CODE_HOSTS[code.kind], code)] if code else [])
    return tuple((config.host or service.host, service.is_upload) for service, config in found)
