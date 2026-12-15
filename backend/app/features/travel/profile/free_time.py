"""Free time for trip planning: school breaks, days off and long weekends merged into windows, and the days off a trip needs.

Pure functions over dates; the service feeds them events and public holidays.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta


@dataclass
class FreeWindow:
    start: date
    end: date
    kinds: list[str] = field(default_factory=list)


def season_of(day: date) -> str:
    """Meteorological season of a date (northern hemisphere, which is how past trips are tagged)."""
    return {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
            6: "summer", 7: "summer", 8: "summer"}.get(day.month, "autumn")


def event_span(start: date, end: date) -> tuple[date, date]:
    """First and last day of an all-day event (the stored end is its last day, inclusive)."""
    return start, max(start, end)


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def long_weekends(holidays: set[date]) -> list[tuple[date, date, str]]:
    """A public holiday on a Friday or Monday gives a three-day weekend; one on a Tuesday or Thursday a four-day one
    when the day between it and the weekend is taken off (reported as a bridge, so the skill can count that day)."""
    spans: list[tuple[date, date, str]] = []
    for day in sorted(holidays):
        weekday = day.weekday()
        if weekday == 4:
            spans.append((day, day + timedelta(days=2), "long weekend"))
        elif weekday == 0:
            spans.append((day - timedelta(days=2), day, "long weekend"))
        elif weekday == 3 and day + timedelta(days=1) not in holidays:
            spans.append((day, day + timedelta(days=3), "bridge"))
        elif weekday == 1 and day - timedelta(days=1) not in holidays:
            spans.append((day - timedelta(days=3), day, "bridge"))
    return spans


def merge_windows(ranges: list[tuple[date, date, str]]) -> list[FreeWindow]:
    """Overlapping or touching ranges become one window that lists every kind it is made of."""
    windows: list[FreeWindow] = []
    for start, end, kind in sorted(ranges):
        if windows and start <= windows[-1].end + timedelta(days=1):
            last = windows[-1]
            last.end = max(last.end, end)
            if kind not in last.kinds:
                last.kinds.append(kind)
        else:
            windows.append(FreeWindow(start, end, [kind]))
    return windows


def pto_days_needed(start: date, end: date, holidays: set[date], pto_days: set[date]) -> list[date]:
    """The workdays (Monday to Friday) of a range that are neither a public holiday nor already a planned day off."""
    return [d for d in days_between(start, end) if d.weekday() < 5 and d not in holidays and d not in pto_days]
