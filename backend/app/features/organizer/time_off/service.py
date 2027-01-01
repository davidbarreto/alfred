import logging
from datetime import date, datetime, time, timedelta
from time import monotonic

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.settings.service import SettingService
from app.features.organizer.calendar_events.recurrence import series_spans
from app.features.organizer.calendar_events.repository import CalendarEventRepository
from app.features.organizer.calendar_events.schemas import EventFilters, EventRead
from app.features.organizer.time_off.rules import PTO_TAG, SCHOOL_TAG, TimeOff, excused_dates
from app.features.planning.settings_service import work_tag
from app.integrations.google_public_holidays.factory import get_planning_holiday_provider

logger = logging.getLogger(__name__)

_MAX_EVENTS = 500
_HOLIDAY_TTL_SECONDS = 12 * 60 * 60
# Public holidays by year: every event and task read asks, the calendar changes about never.
_holiday_cache: dict[int, tuple[float, dict[date, str]]] = {}


class TimeOffService:
    def __init__(self, session: AsyncSession) -> None:
        self._events = CalendarEventRepository(session)
        self._settings = SettingService(session)

    async def get(self, first: date, last: date) -> TimeOff:
        off = TimeOff(work_tag=await work_tag(self._settings))
        holidays = await self._public_holidays(first, last)
        off.work.update(holidays)
        off.school.update(holidays)
        # A booked time off names the day better than the holiday it overlaps.
        for event in await self._time_off_events(first, last):
            for day in _days(event, first, last):
                if PTO_TAG in event.tags:
                    off.work[day] = event.title
                if SCHOOL_TAG in event.tags:
                    off.school[day] = event.title
        return off

    async def _time_off_events(self, first: date, last: date) -> list[EventRead]:
        start, end = datetime.combine(first, time.min), datetime.combine(last, time.max)
        rows = await self._events.get_events(
            EventFilters(
                limit=_MAX_EVENTS, start_from=start, start_to=end, tags=[PTO_TAG, SCHOOL_TAG], q=None, place_id=None,
            )
        )
        events = []
        for row in rows:
            event = EventRead.model_validate(row)
            if not event.all_day:
                continue
            if not event.recurrence_rule:
                events.append(event)
                continue
            try:
                spans = series_spans(
                    event.start_datetime, event.end_datetime, event.recurrence_rule, start, end,
                    event.timezone, set(event.skips), event.overrides,
                )
            except (ValueError, OverflowError) as exc:
                logger.warning("Time off recurrence expansion failed: id=%d error=%s", event.id, exc)
                continue
            events.extend(event.model_copy(update={"start_datetime": s, "end_datetime": e}) for s, e in spans)
        return events

    async def _public_holidays(self, first: date, last: date) -> dict[date, str]:
        provider = get_planning_holiday_provider()
        if provider is None:
            return {}
        found: dict[date, str] = {}
        for year in range(first.year, last.year + 1):
            cached = _holiday_cache.get(year)
            if cached is None or monotonic() - cached[0] > _HOLIDAY_TTL_SECONDS:
                try:
                    items = await provider.get_holidays(date(year, 1, 1), date(year, 12, 31))
                except Exception as exc:
                    logger.warning("Time off: public holidays unavailable: year=%d error=%s", year, exc)
                    continue
                cached = (monotonic(), {item.date: item.name for item in items})
                # An empty answer is a failed calendar (the provider swallows errors): ask again next time.
                if cached[1]:
                    _holiday_cache[year] = cached
            found.update({d: name for d, name in cached[1].items() if first <= d <= last})
        return found


async def excused_by_time_off(
    service: TimeOffService,
    tasks: list[tuple[int, str | None, list[str]]],
    completions: dict[int, list[date]],
    today: date,
) -> dict[int, set[date]]:
    """Per recurring task (id, rule, tags) the dates time off excuses, from its first completion or this week."""
    tagged = [(task_id, rule, tags) for task_id, rule, tags in tasks if rule and tags]
    if not tagged:
        return {}
    this_week = today - timedelta(days=today.weekday())
    first = min([this_week, *(d for task_id, _, _ in tagged for d in completions.get(task_id, []))])
    off = await service.get(first, this_week + timedelta(days=6))
    return {
        task_id: excused_dates(rule, [d for d in {*off.work, *off.school} if off.reason_for(tags, d)])
        for task_id, rule, tags in tagged
    }


def _days(event: EventRead, first: date, last: date) -> list[date]:
    start = max(event.start_datetime.date(), first)
    end = min(event.end_datetime.date(), last)
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]
