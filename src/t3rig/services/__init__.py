"""The services t3rig works with, by their `kind` in `tasks.yaml`. Each has a file here, written
against the contracts in `t3rig.boards`. One that holds cards and code is in both lists."""

from t3rig.boards import Board, Merging, Service
from t3rig.services import github, gitlab

TRACKERS: dict[str, Service[Board]] = {"gitlab": gitlab.SERVICE, "github": github.SERVICE}
CODE_HOSTS: dict[str, Service[Merging]] = {"gitlab": gitlab.SERVICE, "github": github.SERVICE}


def default_host(kind: str) -> str:
    """The address of this kind of service, if the settings name no `host`."""
    return (TRACKERS.get(kind) or CODE_HOSTS[kind]).host
