"""When an agent that Claude's usage limit stopped can go on, from the message it stopped with."""

import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

AFTER_RESET = timedelta(minutes=2)
RETRY = timedelta(minutes=30)  # When the message has no time that can be read.
FARTHEST = timedelta(
    days=32
)  # A reset later than that was misread: a monthly limit is the longest.
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
RESETS = re.compile(
    r"resets (?:(?P<month>[a-z]{3})[a-z]* (?P<day>\d{1,2})(?:, (?P<year>\d{4}))?(?:,| at) )?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d\d))? ?(?P<half>[ap])m \((?P<zone>[^)]+)\)",
    re.I,
)


def goes_on_at(text: str, ended: datetime) -> datetime | None:
    """When to go on after a failed run that ended then with this message. None if it's no usage
    limit, or a monthly one without a time: only a person can raise that."""
    text = " ".join(text.split())  # Some languages' times have a narrow space in them.
    if not text.startswith("You've hit your") or "limit" not in text:
        return None
    if reset := reset_time(text, ended):
        return reset + AFTER_RESET
    return None if "monthly" in text else ended + RETRY


def reset_time(text: str, ended: datetime) -> datetime | None:
    """The first time that the message can mean, counted from when the run ended. A part that can't
    be read, such as a weekday, makes all of it unreadable, so the hour alone is never taken."""
    found = RESETS.search(text)
    if not found or not 1 <= int(found["hour"]) <= 12:
        return None
    hour = int(found["hour"]) % 12 + (12 if found["half"].lower() == "p" else 0)
    try:
        here = ended.astimezone(ZoneInfo(found["zone"]))
        reset = here.replace(hour=hour, minute=int(found["minute"] or 0), second=0, microsecond=0)
        # One in the last minutes is over, and not a day or a year away.
        earliest = ended - AFTER_RESET
        if found["month"]:
            month = MONTHS.index(found["month"].lower()) + 1
            year = int(found["year"] or here.year)
            reset = reset.replace(year=year, month=month, day=int(found["day"]))
            if not found["year"] and reset.astimezone(UTC) <= earliest:
                reset = reset.replace(year=year + 1)
        elif reset.astimezone(UTC) <= earliest:
            reset += timedelta(days=1)
    except (ValueError, LookupError, OSError):  # Such as 30 February, or an unknown time zone.
        return None
    reset = reset.astimezone(UTC)
    return reset if earliest < reset <= ended + FARTHEST else None
