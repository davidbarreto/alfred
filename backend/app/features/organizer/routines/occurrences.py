"""When a routine next happens, derived from its events or its own rule. Nothing is stored."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

from app.features.organizer.calendar_events.recurrence import series_spans
from app.features.organizer.routines.expansion import parse_recurrence

logger = logging.getLogger(__name__)

_AHEAD = timedelta(days=365 * 5)
_BEHIND = timedelta(days=365)


@dataclass(frozen=True)
class Timing:
    """`next_at` is the occurrence now or still to come, `last_at` the latest past one (only when finished)."""

    next_at: datetime | None = None
    last_at: datetime | None = None
    finished: bool = False


def _event_timing(event: Any, now: datetime) -> Timing:
    def upcoming(start: datetime, end: datetime) -> bool:
        return end >= now or (event.all_day and start.date() >= now.date())

    if not event.recurrence_rule:
        start = event.start_datetime
        if upcoming(start, event.end_datetime):
            return Timing(next_at=start)
        return Timing(last_at=start, finished=True)
    try:
        spans = series_spans(
            event.start_datetime,
            event.end_datetime,
            event.recurrence_rule,
            now - _BEHIND,
            now + _AHEAD,
            event.timezone,
            {skip.occurrence_date for skip in event.skips},
            event.overrides,
        )
    except (ValueError, OverflowError) as exc:
        # Unknown is not finished: a routine must not disappear because of a rule we cannot read.
        logger.warning("Routine timing: event_id=%d has an unreadable rule: %s", event.id, exc)
        return Timing()
    next_at = min((start for start, end in spans if upcoming(start, end)), default=None)
    if next_at is not None:
        return Timing(next_at=next_at)
    return Timing(last_at=max((start for start, _ in spans), default=event.start_datetime), finished=True)


def events_timing(events: Sequence[Any], now: datetime) -> Timing:
    """An event routine is finished when it has events and none of them happens again."""
    timings = [_event_timing(event, now) for event in events]
    if timings and all(t.finished for t in timings):
        return Timing(last_at=max(t.last_at for t in timings), finished=True)
    return Timing(next_at=min((t.next_at for t in timings if t.next_at is not None), default=None))


def schedule_timing(routine: Any, now: datetime) -> Timing:
    """A scheduled routine is finished when its COUNT/UNTIL has run out; today still counts."""
    today = datetime.combine(now.date(), time.min)
    at = min((s.window_start for s in routine.steps if s.window_start is not None), default=time.min)
    try:
        rule = parse_recurrence(routine.recurrence_rule, routine.starts_on)
        upcoming = rule.after(today, inc=True)
        if upcoming is not None:
            return Timing(next_at=datetime.combine(upcoming.date(), at))
        return Timing(last_at=rule.before(today), finished=True)
    except (ValueError, TypeError) as exc:
        logger.warning("Routine timing: routine_id=%d has an unreadable rule: %s", routine.id, exc)
        return Timing()
