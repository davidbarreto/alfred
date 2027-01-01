"""The calendar side of a show. A failure here never fails the booking: it is logged and skipped."""
import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.features.location.places.tables import Place
from app.features.organizer.calendar_events.schemas import EventCreate, EventFilters
from app.features.organizer.calendar_events.service import CalendarEventService
from app.shared.utils.links import place_maps_url
from app.shared.utils.timezone import local_timezone

logger = logging.getLogger(__name__)

SHOW_LENGTH = timedelta(minutes=150)
_CLASH_LIMIT = 50


def show_span(day: date, start_time: time | None, zone: str) -> tuple[datetime, datetime]:
    """When the show takes place, in the user's local wall time. With no time it is the whole day."""
    if start_time is None:
        return datetime.combine(day, time.min), datetime.combine(day, time.max)
    start = datetime.combine(day, start_time, tzinfo=ZoneInfo(zone)).astimezone(local_timezone()).replace(tzinfo=None)
    return start, start + SHOW_LENGTH


class ShowCalendar:
    def __init__(self, events_factory: Callable[[], Awaitable[CalendarEventService]]):
        # Built on first use, so reading events never needs the Google token.
        self._events_factory = events_factory
        self._events: CalendarEventService | None = None

    async def _calendar(self) -> CalendarEventService:
        if self._events is None:
            self._events = await self._events_factory()
        return self._events

    async def create(
        self, title: str, place: Place, day: date, start_time: time | None, zone: str, url: str | None
    ) -> int | None:
        start = datetime.combine(day, start_time or time.min)
        links = [url, place_maps_url(place.name, place.city.name, place.maps_url, place.latitude, place.longitude)]
        try:
            event = await (await self._calendar()).create_event(EventCreate(
                title=title,
                description="\n\n".join(link for link in links if link) or None,
                location=place.address or f"{place.name} {place.city.name}",
                start_datetime=start,
                end_datetime=start + SHOW_LENGTH if start_time else start,
                all_day=start_time is None,
                timezone=zone,
                notification_profile="normal",
                place_id=place.id,
            ))
        except Exception as exc:  # Google not authorized, API down, ...: the booking is saved regardless
            logger.warning("Show calendar event not created: error=%s", exc)
            return None
        logger.info("Show calendar event created: event_id=%d", event.id)
        return event.id

    async def delete(self, event_id: int) -> None:
        try:
            await (await self._calendar()).delete_event(event_id)
        except Exception as exc:
            logger.warning("Show calendar event not deleted: event_id=%d error=%s", event_id, exc)

    async def clashes(self, start: datetime, end: datetime, ignore_event_id: int | None = None) -> list[str]:
        """Titles of the calendar events overlapping the span; events marked free do not clash."""
        try:
            events = await (await self._calendar()).get_events(
                EventFilters(start_from=start, start_to=end, limit=_CLASH_LIMIT)
            )
        except Exception as exc:
            logger.warning("Show clashes not checked: error=%s", exc)
            return []
        return [
            f"{e.title} ({'all day' if e.all_day else e.start_datetime.strftime('%H:%M')})"
            for e in events
            if e.id != ignore_event_id and e.availability != "free"
        ]
