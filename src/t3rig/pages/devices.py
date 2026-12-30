"""The devices paired with t3rig, which may use its pages at the network address, and the code that
pairs a new one. Both are in the project's database, as hashes: `t3rig pair` is a process of its
own."""

import hashlib
import re
import secrets
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from hmac import compare_digest
from pathlib import Path
from typing import Any

from t3rig.store.state import database
from t3rig.t3.threads import TaskError

LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # 5 bits each, without those that look alike.
LENGTH = 10
CODE_SECONDS = 10 * 60
TRIES = 5  # Wrong ones, of all devices together. Then the code ends.
UNUSED_SECONDS = 90 * 24 * 60 * 60  # A pairing ends after this long without use.
NOTE_SECONDS = 60  # How often a device's use is saved, at most.

# What browsers call themselves holds the names of others too, so the order matters.
SYSTEMS = ("iPhone", "iPad", "Android", "Windows", "Macintosh", "CrOS", "Linux")
BROWSERS = (
    *(("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet")),
    *(("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"), ("Chrome", "Chrome")),
    ("Safari", "Safari"),
)


def hashed(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def plain(code: str) -> str:
    """The code as it was made: people type small letters, spaces, or an O for a zero."""
    code = re.sub(r"[\s-]", "", code).upper().translate(str.maketrans("OIL", "011"))
    return code.encode(errors="replace").decode()


def new_code(state: Path) -> str:
    """A code that pairs one device, in place of an older one. Only its hash is saved."""
    code = "".join(secrets.choice(LETTERS) for _ in range(LENGTH))
    with database(state) as db:
        db.execute(
            "INSERT OR REPLACE INTO pairing (id, hash, ends, wrong) VALUES (1, ?, ?, 0)",
            (hashed(code), time.time() + CODE_SECONDS),
        )
    return f"{code[:5]}-{code[5:]}"


def describe(agent: str) -> str:
    """A name for a device, from what its browser says, such as "iPhone, Safari"."""
    system = next((name for name in SYSTEMS if name in agent), "Unknown device")
    browser = next((name for mark, name in BROWSERS if mark in agent), "unknown browser")
    return f"{'Mac' if system == 'Macintosh' else system}, {browser}"


class Devices:
    """The paired devices. Only the running t3rig changes them, so it keeps them in memory too. Safe
    from any thread; what writes to the database can block."""

    def __init__(self, state: Path, clock: Callable[[], float] = time.time):
        self.state, self.clock = state, clock
        self.lock = threading.Lock()
        with database(state) as db:
            db.execute("DELETE FROM devices WHERE used <= ?", (clock() - UNUSED_SECONDS,))
            rows = db.execute("SELECT id, hash, name, paired, used FROM devices ORDER BY id")
            names = ("id", "hash", "name", "paired", "used")
            self.known = {row[0]: dict(zip(names, row, strict=True)) for row in rows}

    def pair(self, code: str, name: str) -> str | None:
        """The new device's token if this is the code, or None. A wrong one counts."""
        now = self.clock()
        with self.lock, database(self.state) as db:
            db.execute("BEGIN IMMEDIATE")  # So of two tries at once, each counts.
            found = db.execute("SELECT hash, ends, wrong FROM pairing").fetchone()
            if found is None:
                return None
            wanted, ends, wrong = found
            in_time = 0 < ends - now <= CODE_SECONDS
            right = compare_digest(hashed(plain(code)), wanted)
            if in_time and not right and wrong + 1 < TRIES:
                db.execute("UPDATE pairing SET wrong = wrong + 1")
                return None
            db.execute("DELETE FROM pairing")
            if not (in_time and right):
                return None
            token = secrets.token_urlsafe(32)
            device = {"hash": hashed(token), "name": name, "paired": now, "used": now}
            made = db.execute(
                "INSERT INTO devices (hash, name, paired, used) VALUES (?, ?, ?, ?)",
                tuple(device.values()),
            )
            device["id"] = made.lastrowid
        self.known[device["id"]] = device
        return token

    def find(self, token: str) -> int | None:
        """The device with this token. It may have ended: see `use`."""
        wanted, found = hashed(token.encode(errors="replace").decode()), None
        for device in list(self.known.values()):
            if compare_digest(device["hash"], wanted):
                found = device["id"]
        return found

    def use(self, device_id: int | None) -> bool:
        """Whether this device is paired. If so, this counts as use."""
        now = self.clock()
        with self.lock:
            device = self.known.get(device_id)
            if device is None:
                return False
            if now - device["used"] >= UNUSED_SECONDS:
                del self.known[device_id]  # Its row goes at the next start.
                return False
            if now - device["used"] >= NOTE_SECONDS:
                device["used"] = now
                with suppress(TaskError), database(self.state) as db:  # The next use saves it.
                    db.execute("UPDATE devices SET used = ? WHERE id = ?", (now, device_id))
        return True

    def remove(self, device_id: int) -> None:
        with self.lock:
            with database(self.state) as db:
                db.execute("DELETE FROM devices WHERE id = ?", (device_id,))
            self.known.pop(device_id, None)

    def listed(self) -> list[dict[str, Any]]:
        """For the page, without the hashes, and with the times as the pages take them."""
        now = self.clock()
        return [
            {"id": device["id"], "name": device["name"]}
            | {x: datetime.fromtimestamp(device[x], UTC).isoformat() for x in ("paired", "used")}
            for device in list(self.known.values())
            if now - device["used"] < UNUSED_SECONDS
        ]
