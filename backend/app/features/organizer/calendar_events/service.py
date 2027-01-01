import logging
from datetime import date, datetime, time
from typing import Any

from dateutil.relativedelta import relativedelta
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.protocols.storage import StorageProvider
from app.shared.utils.timezone import local_now, local_timezone
from app.features.organizer.calendar_events.tables import CalendarEvent  # noqa: F401 — registers CalendarEvent with SQLAlchemy mapper
from app.features.organizer.calendar_events.schemas import (
    CalendarSyncResult,
    EventCreate,
    EventUpdate,
    EventFilters,
    EventRead,
)
from app.features.organizer.calendar_events.repository import CalendarEventRepository
from app.features.organizer.calendar_events.recurrence import (
    end_rule_before,
    expand_occurrences,
    occurrence_instance_id,
    series_spans,
)
from app.features.location.places.service import PlaceService
from app.features.organizer.everyday_places.service import EverydayPlaceService
from app.features.organizer.time_off.service import TimeOffService

logger = logging.getLogger(__name__)

_OAUTH_REQUIRED = HTTPException(
    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    detail="Google Calendar not authorized. Open GET /integration/google-calendar/oauth/url to start the flow.",
)
_SYNC_LOOKAHEAD = relativedelta(months=3)

# Planning fields and tags live only in Alfred's DB: they are stripped before every Google call
# and sync() never writes them. An update touching only these fields does not need Google,
# so it works without OAuth and skips the API call.
_ALFRED_ONLY_FIELDS = frozenset({"availability", "presence", "travel_minutes", "routine_id", "place_id", "tags"})


def _for_google(record: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if k not in _ALFRED_ONLY_FIELDS}


def _location_text(location: Any) -> str:
    """What the calendar shows for an event at a location: its address on one line, else its name."""
    lines = [line.strip() for line in (location.address or "").splitlines() if line.strip()]
    return ", ".join(lines) or location.name


def _same_text(a: str | None, b: str | None) -> bool:
    return bool(a and b) and " ".join(a.split()).lower() == " ".join(b.split()).lower()


def _comparable(field: str, value: Any) -> Any:
    if field == "tags":
        return sorted(getattr(tag, "name", tag) for tag in value or [])
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(local_timezone()).replace(tzinfo=None)
    return value


def _changed_fields(event: Any, event_update: EventUpdate) -> dict[str, Any]:
    """Fields of the update that differ from the stored event.

    The portal posts the whole form on every save, so unchanged fields must not count as
    edits: an update that only changes Alfred-only fields never needs Google.
    """
    changed: dict[str, Any] = {}
    for field, value in event_update.model_dump(exclude_unset=True).items():
        if field != "invitees" and _comparable(field, value) == _comparable(field, getattr(event, field)):
            continue
        changed[field] = value
    return changed


def _require_recurring(event: Any) -> None:
    if not event.recurrence_rule:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This event does not repeat; delete it instead"
        )


def _occurrence_span(event: Any, day: date) -> tuple[datetime, datetime]:
    """The (start, end) the series has on `day`; 400 when it does not repeat or has no occurrence that day."""
    _require_recurring(event)
    spans = expand_occurrences(
        event.start_datetime, event.end_datetime, event.recurrence_rule,
        datetime.combine(day, time.min), datetime.combine(day, time.max), event.timezone,
    )
    on_day = [span for span in spans if span[0].date() == day]
    if not on_day:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"The event has no occurrence on {day.isoformat()}"
        )
    return on_day[0]


def _require_occurrence(event: Any, day: date) -> None:
    _occurrence_span(event, day)


class CalendarEventService:

    def __init__(self, provider: StorageProvider | None, session: AsyncSession) -> None:
        self._provider = provider
        self._session = session
        self._repo = CalendarEventRepository(session)
        # Read-only use of places: no hooks, no holiday calendar.
        self._places = PlaceService(session)
        self._time_off = TimeOffService(session)

    async def find_place_id(self, ref: str) -> int:
        """The id of a place given by id or name (an everyday place first, then any in the home city); unknown is a 422."""
        place = await EverydayPlaceService(self._session, self._places).find(ref)
        if place is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown place {ref.strip()!r}; add it first with location add",
            )
        return place.id

    async def _require_place(self, place_id: int | None) -> Any:
        if place_id is None:
            return None
        place = await self._places.get_row(place_id)
        if place is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Unknown place id {place_id}")
        return place

    async def _location_fill(self, event: Any, changed: dict[str, Any], location: Any) -> str | None:
        """The calendar location text to write when the event is linked to `location`, or None to leave it.

        Only when Google can be written, the text was not edited in the same update, the event has no invitees
        (someone else's meeting would change for everyone) and the current text is empty or is the text of the
        location it was linked to before (so re-linking moves it, and text the user typed is never replaced).
        """
        if self._provider is None or location is None or "place_id" not in changed or "location" in changed:
            return None
        invitees = changed.get("invitees", [getattr(i, "email", i) for i in event.invitees])
        if invitees:
            return None
        current = (event.location or "").strip()
        if current:
            old = await self._places.get_row(event.place_id) if event.place_id is not None else None
            if old is None or not any(_same_text(current, text) for text in (_location_text(old), old.name, old.address)):
                return None
        return _location_text(location)

    async def get_distinct_tags(self) -> list[str]:
        return await self._repo.get_distinct_tags()

    async def get_event(self, event_id: int) -> EventRead | None:
        event_orm = await self._repo.get_event(event_id)
        if event_orm is None:
            return None
        return EventRead.model_validate(event_orm)

    async def get_events_by_ids(self, event_ids: list[int]) -> dict[int, EventRead]:
        """The stored events with these ids, keyed by id; ids with no event are left out."""
        return {e.id: EventRead.model_validate(e) for e in await self._repo.get_events_by_ids(event_ids)}

    async def get_events(self, filters: EventFilters) -> list[EventRead]:
        events_orm = await self._repo.get_events(filters)
        occurrences: list[EventRead] = []
        for event_orm in events_orm:
            event_read = EventRead.model_validate(event_orm)
            if not event_read.recurrence_rule:
                occurrences.append(event_read)
                continue
            try:
                spans = series_spans(
                    event_read.start_datetime,
                    event_read.end_datetime,
                    event_read.recurrence_rule,
                    filters.start_from,
                    filters.start_to,
                    event_read.timezone,
                    set(event_read.skips),
                    event_read.overrides,
                )
            except (ValueError, OverflowError) as exc:
                logger.warning(
                    "CalendarEvent recurrence expansion failed: id=%d rule=%r error=%s",
                    event_read.id, event_read.recurrence_rule, exc,
                )
                occurrences.append(event_read)
                continue
            occurrences.extend(
                event_read.model_copy(update={"start_datetime": start, "end_datetime": end}) for start, end in spans
            )
        occurrences = await self._apply_time_off(occurrences, filters.include_time_off)
        occurrences.sort(key=lambda e: e.start_datetime)
        return occurrences

    async def _apply_time_off(self, events: list[EventRead], include: bool) -> list[EventRead]:
        """Leave out (or mark) the recurring occurrences that fall on a day off for their tags.

        Worked out on every read and never stored, so removing the time off brings them back. One-off events
        stay: one put on a day off was put there on purpose.
        """
        days = [e.start_datetime.date() for e in events if e.recurrence_rule and e.tags]
        if not days:
            return events
        off = await self._time_off.get(min(days), max(days))
        result = []
        for event in events:
            reason = off.reason_for(event.tags, event.start_datetime.date()) if event.recurrence_rule else None
            if reason is None:
                result.append(event)
            elif include:
                result.append(event.model_copy(update={"time_off": reason}))
        return result

    async def sync(self, start: date | None = None, end: date | None = None) -> CalendarSyncResult:
        if self._provider is None:
            logger.warning("CalendarEvent sync: Google Calendar not authorized")
            raise _OAUTH_REQUIRED

        sync_start = start or local_now().date()
        sync_end = end or sync_start + _SYNC_LOOKAHEAD
        start_dt = datetime.combine(sync_start, time.min, tzinfo=local_timezone())
        end_dt = datetime.combine(sync_end, time.min, tzinfo=local_timezone())

        records = await self._provider.list(
            {"start_from": start_dt, "start_to": end_dt}, self._session
        )

        created = 0
        updated = 0
        for record in records:
            provider_id = record.pop("id")
            series_id = record.pop("recurring_event_id", None)
            original_start = record.pop("original_start", None)
            if series_id is not None:
                if await self._sync_exception(provider_id, series_id, original_start, record):
                    updated += 1
                continue
            existing = await self._repo.get_event_by_provider_id(provider_id)
            if existing is not None:
                await self._repo.update_event(existing.id, EventUpdate(**record))
                updated += 1
            else:
                await self._repo.create_event(EventCreate(**record), provider_id)
                created += 1

        logger.info(
            "CalendarEvent sync: start=%s end=%s created=%d updated=%d",
            sync_start, sync_end, created, updated,
        )
        return CalendarSyncResult(created=created, updated=updated, start=sync_start, end=sync_end)

    async def _sync_exception(
        self, provider_id: str, series_id: str, original_start: datetime | None, record: dict[str, Any]
    ) -> bool:
        """Store a modified instance of a synced series as an override of that series, not as an event of its own."""
        series = await self._repo.get_event_by_provider_id(series_id)
        if series is None or original_start is None:
            logger.debug("CalendarEvent sync: exception %s skipped (series not stored or no original start)", provider_id)
            return False
        await self._repo.set_override(series, original_start.date(), record["start_datetime"], record["end_datetime"])
        # Earlier syncs imported the instance as a standalone event, which would now show twice.
        duplicate = await self._repo.get_event_by_provider_id(provider_id)
        if duplicate is not None:
            await self._repo.delete_event(duplicate.id)
        return True

    async def create_event(self, event_create: EventCreate) -> EventRead:
        if self._provider is None:
            logger.warning("CalendarEvent create: Google Calendar not authorized")
            raise _OAUTH_REQUIRED
        location = await self._require_place(event_create.place_id)
        if location is not None and not (event_create.location or "").strip() and not event_create.invitees:
            event_create = event_create.model_copy(update={"location": _location_text(location)})
            logger.info("CalendarEvent location text filled from its place: place_id=%d", location.id)
        event_record = await self._provider.create(_for_google(event_create.model_dump()), self._session)
        # The provider converts start/end into the user's local timezone before returning;
        # persist that converted value instead of the caller's raw payload so the naive
        # DB datetime matches what _from_google_event guarantees elsewhere (see sync()).
        converted = event_create.model_copy(update={
            "start_datetime": event_record["start_datetime"],
            "end_datetime": event_record["end_datetime"],
            "timezone": event_record["timezone"],
        })
        event_orm = await self._repo.create_event(converted, event_record["id"])
        logger.info("CalendarEvent created: id=%d title=%r", event_orm.id, event_create.title)
        return EventRead.model_validate(event_orm)

    async def update_event(self, event_id: int, event_update: EventUpdate) -> EventRead | None:
        location = (
            await self._require_place(event_update.place_id)
            if "place_id" in event_update.model_fields_set else None
        )
        event = await self._repo.get_event(event_id) if event_update.model_fields_set else None
        if event is not None:
            changed = _changed_fields(event, event_update)
            fill = await self._location_fill(event, changed, location)
            if fill is not None:
                # The calendar location follows the linked location, so this update now goes to Google too.
                event_update = EventUpdate(**{**event_update.model_dump(exclude_unset=True), "location": fill})
                changed["location"] = fill
                logger.info("CalendarEvent location text filled from its place: id=%d place_id=%d", event_id, location.id)
            if set(changed) <= _ALFRED_ONLY_FIELDS:
                return await self._update_alfred_only(event_id, EventUpdate(**changed))
        if self._provider is None:
            logger.warning("CalendarEvent update: Google Calendar not authorized")
            raise _OAUTH_REQUIRED
        event = event or await self._repo.get_event(event_id)
        if event is None:
            logger.debug("CalendarEvent update: id=%d not found", event_id)
            return None
        event_record = await self._provider.update(
            event.provider_id,
            _for_google(event_update.model_dump(exclude_unset=True)),
            self._session,
        )
        # Same timezone-conversion guarantee as create_event: always resync the naive
        # start/end/timezone from the provider's response, even when this update didn't
        # touch them, so previously-uncoverted events self-heal on the next edit.
        converted = event_update.model_copy(update={
            "start_datetime": event_record["start_datetime"],
            "end_datetime": event_record["end_datetime"],
            "timezone": event_record["timezone"],
        })
        event_orm = await self._repo.update_event(event_id, converted)
        logger.info("CalendarEvent updated: id=%d fields=%s", event_id, list(event_update.model_dump(exclude_unset=True).keys()))
        return EventRead.model_validate(event_orm)

    async def _update_alfred_only(self, event_id: int, event_update: EventUpdate) -> EventRead | None:
        event_orm = await self._repo.update_event(event_id, event_update)
        logger.info(
            "CalendarEvent planning fields updated: id=%d fields=%s",
            event_id, list(event_update.model_dump(exclude_unset=True).keys()),
        )
        return EventRead.model_validate(event_orm)

    async def skip_occurrence(self, event_id: int, occurrence_date: date) -> EventRead | None:
        """Leave one occurrence of a recurring event out of every view. Alfred-only: Google is not told."""
        event = await self._repo.get_event(event_id)
        if event is None:
            logger.debug("CalendarEvent skip: id=%d not found", event_id)
            return None
        _require_occurrence(event, occurrence_date)
        if await self._repo.add_skip(event, occurrence_date):
            logger.info("CalendarEvent occurrence skipped: id=%d title=%r date=%s", event_id, event.title, occurrence_date)
        return EventRead.model_validate(event)

    async def unskip_occurrence(self, event_id: int, occurrence_date: date) -> EventRead | None:
        event = await self._repo.get_event(event_id)
        if event is None:
            logger.debug("CalendarEvent unskip: id=%d not found", event_id)
            return None
        if not await self._repo.remove_skip(event, occurrence_date):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"{occurrence_date} is not a skipped date of this event"
            )
        logger.info("CalendarEvent occurrence restored: id=%d title=%r date=%s", event_id, event.title, occurrence_date)
        return EventRead.model_validate(event)

    async def reschedule_occurrence(
        self, event_id: int, occurrence_date: date, start: datetime, end: datetime | None = None
    ) -> EventRead | None:
        """Move one occurrence of a recurring event to another time, written through to Google as an exception.

        Without an `end` the occurrence keeps its original length."""
        event = await self._repo.get_event(event_id)
        if event is None:
            logger.debug("CalendarEvent reschedule: id=%d not found", event_id)
            return None
        original_start, original_end = _occurrence_span(event, occurrence_date)
        if end is None:
            end = start + (original_end - original_start)
        if event.all_day:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Moving a single all-day occurrence is not supported"
            )
        if any(skip.occurrence_date == occurrence_date for skip in event.skips):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{occurrence_date.isoformat()} is skipped; unskip it before moving it",
            )
        if end <= start:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The end must be after the start")
        if self._provider is None:
            logger.warning("CalendarEvent reschedule: Google Calendar not authorized")
            raise _OAUTH_REQUIRED
        record = await self._provider.update(
            occurrence_instance_id(event.provider_id, original_start),
            {"start_datetime": start, "end_datetime": end},
            self._session,
        )
        await self._repo.set_override(event, occurrence_date, record["start_datetime"], record["end_datetime"])
        logger.info("CalendarEvent occurrence moved: id=%d title=%r date=%s", event_id, event.title, occurrence_date)
        return EventRead.model_validate(event)

    async def restore_occurrence(self, event_id: int, occurrence_date: date) -> EventRead | None:
        """Put a moved occurrence back at its series time (also written through to Google)."""
        event = await self._repo.get_event(event_id)
        if event is None:
            logger.debug("CalendarEvent restore time: id=%d not found", event_id)
            return None
        if not any(o.occurrence_date == occurrence_date for o in event.overrides):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"{occurrence_date} is not a moved date of this event"
            )
        if self._provider is None:
            logger.warning("CalendarEvent restore time: Google Calendar not authorized")
            raise _OAUTH_REQUIRED
        original_start, original_end = _occurrence_span(event, occurrence_date)
        await self._provider.update(
            occurrence_instance_id(event.provider_id, original_start),
            {"start_datetime": original_start, "end_datetime": original_end},
            self._session,
        )
        await self._repo.remove_override(event, occurrence_date)
        logger.info("CalendarEvent occurrence restored to series time: id=%d title=%r date=%s", event_id, event.title, occurrence_date)
        return EventRead.model_validate(event)

    async def end_series(self, event_id: int, from_date: date) -> EventRead | None:
        """Stop a recurring event so its last occurrence is the one before `from_date` (written through to Google)."""
        event = await self._repo.get_event(event_id)
        if event is None:
            logger.debug("CalendarEvent end series: id=%d not found", event_id)
            return None
        _require_recurring(event)
        if from_date <= event.start_datetime.date():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="That date is not after the first occurrence; delete the event to remove the whole series",
            )
        remaining = expand_occurrences(
            event.start_datetime, event.end_datetime, event.recurrence_rule,
            datetime.combine(from_date, time.min), None, event.timezone,
        )
        if not remaining:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="The series already ends before that date"
            )
        rule = end_rule_before(event.recurrence_rule, from_date, event.all_day)
        logger.info("CalendarEvent series ended: id=%d title=%r from=%s", event_id, event.title, from_date)
        has_stale_overrides = any(o.occurrence_date >= from_date for o in event.overrides)
        updated = await self.update_event(event_id, EventUpdate(recurrence_rule=rule))
        if updated is None or not has_stale_overrides:
            return updated
        # Moved occurrences on or after the new end no longer exist in the series.
        await self._repo.remove_overrides_from(event, from_date)
        return await self.get_event(event_id)

    async def delete_event(self, event_id: int) -> None:
        if self._provider is None:
            logger.warning("CalendarEvent delete: Google Calendar not authorized")
            raise _OAUTH_REQUIRED
        event = await self._repo.get_event(event_id)
        if event:
            await self._provider.delete(event.provider_id, self._session)
            await self._repo.delete_event(event_id)
            logger.info("CalendarEvent deleted: id=%d", event_id)
        else:
            logger.debug("CalendarEvent delete: id=%d not found", event_id)
