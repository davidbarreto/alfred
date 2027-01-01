"""Which days are time off, and what they silence.

The user's own `pto` and public holidays stop work; `school holidays` and public holidays stop school.
Someone else's days off are tagged `pto <name>` and silence nothing.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Collection

from app.features.organizer.tasks.recurrence import parse_byday

PTO_TAG = "pto"
SCHOOL_TAG = "school holidays"
SCHOOL_ITEM_TAG = "school"
_WORKWEEK = 5


def is_pto_tag(name: str) -> bool:
    """`pto` (the user's) or `pto <name>` (someone else's)."""
    return name == PTO_TAG or name.startswith(f"{PTO_TAG} ")


@dataclass(frozen=True)
class TimeOff:
    """Days off in a range: each maps to what made it one."""

    work_tag: str
    work: dict[date, str] = field(default_factory=dict)
    school: dict[date, str] = field(default_factory=dict)

    def reason_for(self, tags: Collection[str], day: date) -> str | None:
        """Why something with these tags is silent on `day`, or None."""
        names = {t.lower() for t in tags}
        if self.work_tag.lower() in names and day in self.work:
            return self.work[day]
        if SCHOOL_ITEM_TAG in names and day in self.school:
            return self.school[day]
        return None


def excused_dates(rule: str, off_days: Collection[date]) -> set[date]:
    """The dates of a recurring task that time off excuses, so they are neither missed nor break a streak."""
    if "FREQ=DAILY" in rule:
        return set(off_days)
    if "FREQ=WEEKLY" in rule:
        byday = parse_byday(rule)
        if byday:
            return {d for d in off_days if d.weekday() in byday}
        # Due any day of the week: only a week with no working day left excuses it.
        mondays = {d - timedelta(days=d.weekday()) for d in off_days}
        return {m for m in mondays if all(m + timedelta(days=i) in off_days for i in range(_WORKWEEK))}
    return set()
