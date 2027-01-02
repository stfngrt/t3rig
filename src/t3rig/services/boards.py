"""The two contracts between t3rig and the services it works with. A *tracker* holds the cards: see
`Board`. A *code host* holds the code and its merge requests: see `Merging`. A *service*, such as
GitLab, can be either or both, and is described by a `Service`.

To add one, write a file in `t3rig/services/` and register it in its `__init__.py`. Nothing else
asks which service is in use. All methods raise `TrackerError` if the service can't be reached or
gives an answer that can't be used, and t3rig then tries again at its next poll.
"""

import re
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any, Protocol

MERGED = 10  # How many merged merge requests are listed, the last ones, and as many closed ones.


class TrackerError(Exception):
    """A tracker command failed or couldn't run."""


class Missing(TrackerError):
    """The service answered that there's no such thing, so asking again is no use."""


@dataclass(frozen=True)
class Card:
    id: str  # The tracker's own id, such as "42". Some trackers use keys like "APP-42".
    title: str
    body: str
    url: str
    labels: frozenset[str]
    state: str | None  # One of `STATES`'s keys, or None when the card is in no mapped column.
    # The names of its columns when it has the labels of several, and then no `state`. Which one was
    # meant is for a person to say, so nothing is done on the card until one is left.
    conflict: tuple[str, ...] = ()

    @property
    def ref(self) -> str:
        return card_ref(self.id)

    @property
    def problem(self) -> str:
        """What's wrong with a card in several columns, and what to do about it."""
        two = len(self.conflict) == 2
        names = f"{', '.join(self.conflict[:-1])} and {self.conflict[-1]}"
        return (
            f"in {'two' if two else len(self.conflict)} columns, {names}: "
            f"remove {'one' if two else 'all but one'} of the labels in the tracker"
        )


def card_ref(card_id: str) -> str:
    """How people write a card's id: `#42`, or a key as it is."""
    return f"#{card_id}" if card_id.isdigit() else card_id


@dataclass(frozen=True)
class Comment:
    """A comment on a card, or on the open merge request from a card's branch."""

    id: int | str  # Text on a GitHub pull request, which has several rows of ids.
    card: str  # The card's id.
    url: str
    body: str
    merge_request: bool = False


def same_text(one: str, other: str) -> bool:
    """Whether a tracker shows one of these texts for the other. It can change the spaces at
    both ends, and escape a line that it would take for a command, such as `/close`. Any other
    space counts, since Markdown gives it a meaning."""

    def plain(body: str) -> str:
        return re.sub(r"(?m)^\\/", "/", body.replace("\r", "")).strip()

    return plain(one) == plain(other)


def by_person(body: str) -> bool:
    """Whether a person wrote this comment. Agents post from the operator's account too, and sign
    with a line that starts with 🤖, at the top or the bottom. A
    quoted signature doesn't count. t3rig's own comments start with its name."""
    lines = [line.lstrip(" \t*_#-") for line in body.splitlines() if line.strip()] or [""]
    signed = lines[0].startswith("🤖") or lines[-1].startswith("🤖")
    return not signed and not body.lstrip().startswith(("t3rig:", "t3rig ·"))


@dataclass(frozen=True)
class Label:
    """A label of the tracker, as it shows it."""

    name: str
    color: str = ""  # Such as `#1f75cb`. "" if the service has none.
    description: str = ""


class Board(Protocol):
    """A tracker: where the cards are.

    Every method is needed. Two may do less: `setup` may create nothing, and `move` may refuse to
    put a card in no column.

    - Ids: a card's id is text that `worktrees.card_branch` accepts, such as `42` or `APP-12`, since
      its branch is `issue-<id>`. A comment's id is a whole number, and they rise with time across
      the whole tracker.
    - Links: every card has one, and every comment one of its own, which also tells comments apart.
      None may be empty. They can lead to any address the operator can open.
    - Columns: `BoardConfig.states` names them. Whether a column is a label or a status is the
      service's own business.
    """

    def cards(self) -> list[Card]:
        """Every open card, in the order to take them. A missing card withdraws authorization, so
        raise TrackerError rather than return an incomplete list."""
        ...

    def card(self, card_id: str) -> Card:
        """One card, also a closed one. Where it is isn't told: `state` is None. Raise `Missing`,
        a TrackerError, if there's no such card."""
        ...

    def comments(self, card_id: str) -> list[tuple[int, str]]:
        """A card's comments, also a closed one's, oldest first, with their ids. Only from people
        with access to the project, since agents are given them. Raise TrackerError if that can't be
        found out."""
        ...

    def comment_url(self, card: Card, comment_id: int) -> str:
        """The link to one of a card's comments. It's asked for often, so contact nothing."""
        ...

    def own_comments(self, after: int | None) -> tuple[int, list[Comment]]:
        """The comments made with the account t3rig is signed in with, oldest first, and where to
        go on next time: pass that as `after`. With None there are no comments, only the place."""
        ...

    def create(self, title: str, body: str, label: str | None, again: bool) -> Card:
        """Open a card with this text, and with this label if there's one, so that `cards` lists
        it. It's in no column, unless it was found. `again`: an earlier try failed, but may have
        worked all the same. An open card with the same title and text (see `same_text`) is then
        given back, with its own labels and column, and no second one is made. As in `comment`,
        nothing in the text may act as a command."""
        ...

    def comment(self, card_id: str, body: str) -> None:
        """Post this Markdown on the card. It can hold an agent's reply, so nothing in it may act
        as a command to the tracker."""
        ...

    def move(self, card: Card, state: str | None) -> None:
        """Put the card in this state's column, out of the one it was in. This must work for every
        state in `states`. None is no column, which only a person asks for, on the board page. A
        service that can't do that raises TrackerError, says what to do instead and changes
        nothing."""
        ...

    def update(
        self,
        card: Card,
        body: str | None = None,
        add: str | None = None,
        remove: str | None = None,
    ) -> None:
        """Replace the card's description, or add and remove a label."""
        ...

    def close(self, card: Card) -> None:
        """Close the card, so that `cards` leaves it out."""
        ...

    def setup(self, selectors: list[str]) -> list[str]:
        """Create what's missing for these selector labels and the columns, and change nothing that
        exists. Says what it made, one line each."""
        ...

    def labels(self) -> list[Label]:
        """Every label there is, also those that t3rig doesn't use. Raise TrackerError rather than
        return an incomplete list."""
        ...

    def create_label(self, name: str) -> None:
        """Create a label that chooses a card's workflow or role, in the color that `setup` gives
        those. One that exists stays as it is, which is no error."""
        ...

    def change_label(self, name: str, color: str, description: str) -> None:
        """Give a label this color, such as `#1f75cb`, and this description, which can be empty.
        Raise `Missing` if there's no such label. t3rig never deletes one."""
        ...


@dataclass(frozen=True)
class Check:
    """One of the checks that the code host ran on a merge request's newest commit."""

    name: str
    result: str  # "passed", "skipped", "failed", "running", or "unclear" for any other end.


@dataclass(frozen=True)
class MergeRequest:
    """The newest merge request from a card's branch, as far as t3rig needs it."""

    iid: str
    url: str
    state: str  # "opened", "merged" or "closed".
    sha: str  # Its newest commit.
    behind: bool = False  # The default branch moved on, so it can't be merged as it is.
    conflict: bool = False
    # Its newest pipeline's status. t3rig acts on "failed" and "success"; any other is neither.
    pipeline: str | None = None
    # `merge_request` leaves out the rest, which is for the page that lists them.
    title: str = ""
    branch: str | None = None  # None if it's from a fork: anyone can name a branch there.
    opened: str = ""  # When, as ISO 8601.
    merged: str = ""
    closed: str = ""  # When it was closed without merging.
    comments: bool = False  # Open ones that the host wants resolved before a merge.
    refused: str = ""  # Another reason why the host doesn't allow the merge, for a person.
    mergeable: bool = False  # The host says that nothing is in the way.
    size: tuple[int, int, int] | None = None  # Lines added and removed, files changed.
    checks: tuple[Check, ...] = ()  # Only of an open one, and only if the host has their names.

    def card(self, known: Collection[str]) -> str | None:
        """The card whose branch this is from, by id, also if that card is gone from the board."""
        card_id = (self.branch or "").removeprefix("issue-")
        if card_id == self.branch or not card_id:
            return None
        return card_id if card_id in known or re.fullmatch(r"[0-9]+", card_id) else None


class Merging(Protocol):
    """A code host: where the code and its merge requests are. It can be the board's or another one.

    Every method is needed. A merge request belongs to a card through its branch, `issue-<id>`, and
    never counts for the card if it's from a fork.
    """

    def commit_url(self, sha: str) -> str:
        """The link to a commit, whose id can be shortened. It contacts nothing."""
        ...

    def changes_url(self, request_url: str) -> str:
        """The link to what a merge request changes, from its own link. It contacts nothing."""
        ...

    def merge_request(self, branch: str) -> MergeRequest | None:
        """The newest merge request from this branch of the repository itself, in any state, or
        None. Never one from a fork: anyone can name a branch there."""
        ...

    def merge_requests(self) -> list[MergeRequest]:
        """Every open one, also from forks, and the `MERGED` that were merged last, and as many
        closed without merging. It's asked for at every poll, so the number of requests mustn't
        grow with the merge requests."""
        ...

    def every_merge_request(self, page: int) -> list[MergeRequest]:
        """One page of all there ever were, in any state and also from forks: the newest first, by
        when they were opened. Pages count from 1, and one after the last is empty. Asked for only
        to fill in what t3rig hasn't seen, so what's in the way of a merge isn't needed."""
        ...

    def merge_request_notes(self, iid: str) -> list[tuple[int | str, str]]:
        """Its comments, oldest first, with their ids. Only from people with access, as in
        `Board.comments`, and not the host's own system notes. Whole numbers are one rising row
        of ids; text can be in any order."""
        ...

    def own_remarks(self, after: Any) -> tuple[Any, list[Comment]]:
        """As `Board.own_comments`, for the open merge requests from cards' branches only. The
        place to go on from is this host's own, and can be written as JSON."""
        ...


@dataclass(frozen=True)
class BoardConfig:
    """`tracker` or `code`, exactly as in `tasks.yaml`: the state file's name is made from it."""

    kind: str
    repo: str  # What the service calls a project, such as `owner/app`.
    states: dict[str, str]  # The name of each state's column. Empty for `code`.
    project_id: str | None = None
    host: str | None = None  # Only if it's named. The service knows its default.


@dataclass(frozen=True)
class Service[Adapter]:
    """What t3rig knows about a service without contacting it. Register it in `services.TRACKERS`,
    where `connect` gives a `Board`, in `services.CODE_HOSTS`, where it gives a `Merging`, or in
    both, if what it gives is both."""

    name: str  # For people, such as "GitHub".
    host: str  # The address used without `host` in the settings, such as `github.com`.
    connect: Callable[[BoardConfig], Adapter]  # It contacts nothing yet.
    # What's wrong with `repo`, `project_id` or `host` in these settings, or None. The text names
    # the entry they're in, `tracker` or `code`. Refuse a `project_id` that the service doesn't use.
    problem: Callable[[BoardConfig, str], str | None]
    program: str | None = None  # The program it needs on the PATH, if any.
    # The command to sign in, for the `host` in the settings. Needed with a `program`.
    sign_in: Callable[[str | None], str] | None = None
    # Whether `own_comments` has those on merge requests too, if the board and the code are in one
    # repository. One object is then both, so that comments are read once.
    one_list: bool = False
    # Whether this path on its host is a file someone uploaded, such as into a comment. The pages
    # load such pictures by themselves, whoever wrote the text, so accept no other paths.
    is_upload: Callable[[str], bool] = lambda path: False
