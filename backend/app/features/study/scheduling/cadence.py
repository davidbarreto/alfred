"""Drill cadence: RRULE strings such as FREQ=DAILY or FREQ=WEEKLY;BYDAY=MO,WE,FR. Pure functions on local dates."""
from datetime import date, datetime, timedelta

from dateutil.rrule import rrulestr

_SUPPORTED_FREQS = ("FREQ=DAILY", "FREQ=WEEKLY")


class InvalidCadenceError(ValueError):
    pass


def _rule(rule: str, anchor: date):
    """The rule's occurrences, starting no earlier than `anchor` (which also fixes the weekday of a bare weekly rule)."""
    try:
        return rrulestr(rule.removeprefix("RRULE:"), dtstart=datetime.combine(anchor, datetime.min.time()))
    except (ValueError, TypeError, KeyError) as exc:
        raise InvalidCadenceError(f"Invalid cadence rule: {rule!r}") from exc


def validate_cadence(rule: str) -> str:
    """Return the rule when it is a usable daily/weekly RRULE, else raise InvalidCadenceError."""
    cleaned = rule.strip().removeprefix("RRULE:")
    if not any(freq in cleaned for freq in _SUPPORTED_FREQS):
        raise InvalidCadenceError("Cadence must be a daily or weekly rule, e.g. FREQ=DAILY or FREQ=WEEKLY;BYDAY=MO,TH")
    if "COUNT=" in cleaned or "UNTIL=" in cleaned:
        raise InvalidCadenceError("Cadence cannot end (no COUNT or UNTIL)")
    _rule(cleaned, date(2026, 1, 5))
    return cleaned


def first_on_or_after(rule: str, anchor: date, day: date) -> date:
    """The first cadence day on or after `day`."""
    found = _rule(rule, anchor).after(datetime.combine(max(day, anchor), datetime.min.time()), inc=True)
    return found.date()


def next_after(rule: str, anchor: date, day: date) -> date:
    """The first cadence day strictly after `day`."""
    return first_on_or_after(rule, anchor, max(day, anchor - timedelta(days=1)) + timedelta(days=1))


def sessions_per_week(rule: str) -> int:
    """How many sessions the rule asks for in a Monday-based week (at least 1)."""
    monday = date(2026, 1, 5)
    start = datetime.combine(monday, datetime.min.time())
    count = len(_rule(rule, monday).between(start, start + timedelta(days=6), inc=True))
    return max(1, count)
