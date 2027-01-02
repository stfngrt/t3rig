"""The services t3rig works with, by their `kind` in `tasks.yaml`. Each has a file here, written
against the contracts in `boards.py`. One that holds cards and code is in both lists."""

from collections.abc import Callable

from t3rig.services import github, gitlab
from t3rig.services.boards import Board, BoardConfig, Merging, Service

TRACKERS: dict[str, Service[Board]] = {"gitlab": gitlab.SERVICE, "github": github.SERVICE}
CODE_HOSTS: dict[str, Service[Merging]] = {"gitlab": gitlab.SERVICE, "github": github.SERVICE}


def service_of(config: BoardConfig) -> Service:
    return TRACKERS.get(config.kind) or CODE_HOSTS[config.kind]


def repo_address(config: BoardConfig) -> str:
    """The repository with its host, such as `github.com/owner/app`."""
    return f"{config.host or service_of(config).host}/{config.repo}"


def uploads(*configs: BoardConfig | None) -> tuple[tuple[str, Callable[[str], bool]], ...]:
    """The hosts whose uploaded pictures the pages show, each with what tells an upload's path."""
    found = [(service_of(config), config) for config in configs if config]
    return tuple((config.host or service.host, service.is_upload) for service, config in found)
