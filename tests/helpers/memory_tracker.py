"""A tracker that keeps its cards in memory, only for the tests. It shows that a tracker needs no
website, no program, no code and no numbers as ids: its cards are `APP-12` and the like."""

from dataclasses import replace

from t3rig.services import TRACKERS
from t3rig.services.boards import (
    BoardConfig,
    Card,
    Comment,
    Label,
    Missing,
    Service,
    TrackerError,
    same_text,
)

ME, FRIEND, STRANGER = 1, 2, 3


class Memory:
    """The cards, which outlast a connection to them."""

    clears = True  # It can move a card to no column.

    def __init__(self):
        self.rows: dict[str, Card] = {}
        self.notes: list[tuple[int, str, int, str]] = []  # Id, card, author and text.
        self.gone: set[str] = set()  # The closed cards.
        self.labels = {"other": Label("other", "#112233", "Not t3rig's")}
        self.locked = False  # Whether it can't say who has access.
        self.hides = False  # Whether the next new card's answer is lost.
        self.broken = 0  # The page that can't be read. All its lists have one.

    def register(self, monkeypatch):
        service = Service("Memory", "tracker.invalid", self.connect, problem)
        monkeypatch.setitem(TRACKERS, "memory", service)

    def connect(self, config):
        return MemoryBoard(self, config)

    # What the shared tests ask of every stand-in: see test_services.py.

    def add(self, number, state=None, labels=()):
        card_id = f"APP-{number}"
        url = f"https://tracker.invalid/{card_id}"
        self.rows[card_id] = Card(card_id, f"Card {number}", "", url, frozenset(labels), state)
        return card_id

    def say(self, card_id, body, author=ME):
        self.notes.append((len(self.notes) + 1, card_id, author, body))

    def is_open(self, card_id):
        return card_id not in self.gone

    def read(self):
        if self.broken:
            raise TrackerError("the cards can't be read")


def problem(config: BoardConfig, where: str) -> str | None:
    return "Memory has no projects" if config.project_id else None


class MemoryBoard:
    def __init__(self, store, config):
        self.store, self.config = store, config

    def cards(self):
        self.store.read()
        return [card for i, card in self.store.rows.items() if i not in self.store.gone]

    def card(self, card_id):
        self.store.read()
        if card_id not in self.store.rows:
            raise Missing(card_id)
        return replace(self.store.rows[card_id], state=None)

    def comments(self, card_id):
        self.store.read()
        if self.store.locked:
            raise TrackerError("can't tell who has access")
        return [(i, x) for i, card, who, x in self.store.notes if card == card_id and who < 3]

    def comment_url(self, card, comment_id):
        return f"{card.url}#{comment_id}"

    def own_comments(self, after):
        self.store.read()
        newest = len(self.store.notes)
        if after is None:
            return newest, []
        return newest, [
            Comment(i, card, self.comment_url(self.store.rows[card], i), text)
            for i, card, who, text in self.store.notes
            if i > after and who == ME
        ]

    def stored(self, body):
        return body

    def create(self, title, body, label):
        for card in self.cards():
            if same_text(card.title, title) and same_text(card.body, body):
                return card
        card_id = self.store.add(len(self.store.rows) + 1, labels=[label] if label else [])
        self.change(self.store.rows[card_id], title=title, body=body)
        if self.store.hides:
            self.store.hides = False
            raise TrackerError("timed out")
        return self.store.rows[card_id]

    def comment(self, card_id, body):
        self.store.say(card_id, body)

    def move(self, card, state):
        assert state is None or state in self.config.states
        self.change(card, state=state)

    def update(self, card, body=None, add=None, remove=None):
        now = self.store.rows[card.id]
        labels = now.labels - {remove} | ({add} if add else set())
        self.change(card, body=now.body if body is None else body, labels=labels)

    def change(self, card, **fields):
        self.store.rows[card.id] = replace(self.store.rows[card.id], **fields)

    def close(self, card):
        self.store.gone.add(card.id)

    def setup(self, selectors):
        return []

    def labels(self):
        self.store.read()
        return list(self.store.labels.values())

    def create_label(self, name):
        self.store.read()
        self.store.labels.setdefault(name, Label(name, "#737278"))

    def change_label(self, name, color, description):
        self.store.read()
        if name not in self.store.labels:
            raise Missing(name)
        self.store.labels[name] = Label(name, color, description)
