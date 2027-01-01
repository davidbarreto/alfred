import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.culture.constants import normalize_name
from app.features.culture.events.calendar import ShowCalendar, show_span
from app.features.culture.events.repository import EventRepository
from app.features.culture.events.schemas import (
    EventActionResult, EventAttend, EventBook, EventCreate, EventFilters, EventRead, EventUpdate, EventUpsert,
)
from app.features.culture.events.tables import Event
from app.features.culture.favourites.repository import FavouriteRepository
from app.features.culture.settings.schemas import parse_category_activities
from app.features.culture.settings.service import CultureSettingsService
from app.features.location.cities.repository import CityRepository
from app.features.location.places.schemas import PlaceCreate
from app.features.location.places.service import PlaceService
from app.features.location.places.tables import Place
from app.features.organizer.activities.schemas import ActivityFilters, ActivityLogCreate
from app.features.organizer.activities.service import ActivityService
from app.features.travel.visits.calendar_sync import VisitCalendarSync
from app.features.travel.visits.schemas import VisitCreate, VisitUpdate
from app.features.travel.visits.service import VisitService
from app.shared.utils.timezone import local_naive_now, local_today

logger = logging.getLogger(__name__)

# Fields an update cannot clear.
_NOT_NULL = ("category", "title", "city_id", "starts_on")
# When a show with no time is logged as an activity.
_DEFAULT_SHOW_TIME = time(20, 0)
# A visit marked visited from travel still gets its activity logged this long after.
_ACTIVITY_BACKFILL_DAYS = 30
# Performers are matched to favourites of these kinds, by name.
_PERFORMER_KINDS = ("artist", "band", "composer", "company", "director", "actor", "work", "song")


class EventNotFoundError(Exception):
    pass


class EventConflictError(Exception):
    """The event is in the wrong state for the request (409)."""


class EventValidationError(ValueError):
    """The request is well formed but breaks a rule (422)."""


def _read(event: Event, today: date) -> EventRead:
    visit = event.visit
    outcome = None
    if event.status == "booked" and visit is not None:
        if visit.status == "visited":
            outcome = "attended"
        elif visit.status == "missed":
            outcome = "missed"
        elif visit.visit_date is not None:
            outcome = "upcoming" if visit.visit_date >= today else "ask"
    values = {name: getattr(event, name) for name in EventRead.model_fields if hasattr(event, name)}
    if event.venue_place is not None:
        values["venue_name"] = event.venue_place.name
    if visit is not None:
        values.update(
            visit_date=visit.visit_date, visit_time=visit.visit_time, venue_grade=visit.grade,
            trip_id=visit.trip_id, trip_name=visit.trip_name,
        )
    values["outcome"] = outcome
    return EventRead.model_validate(values, from_attributes=True)


class EventService:
    def __init__(
        self, session: AsyncSession, places: PlaceService, visits: VisitService, calendar: ShowCalendar,
        zones: VisitCalendarSync, activities: ActivityService,
    ) -> None:
        self._repo = EventRepository(session)
        self._favourites = FavouriteRepository(session)
        self._cities = CityRepository(session)
        self._settings = CultureSettingsService(session)
        self._places = places
        self._visits = visits
        self._calendar = calendar
        self._zones = zones
        self._activities = activities

    async def _require(self, event_id: int) -> Event:
        event = await self._repo.get_event(event_id)
        if event is None:
            raise EventNotFoundError(f"Event {event_id} not found")
        return event

    async def get_events(self, filters: EventFilters) -> list[EventRead]:
        today = local_today()
        events = await self._repo.get_events(filters, today, local_naive_now())
        logger.debug("Culture events listed: count=%d", len(events))
        return [_read(e, today) for e in events]

    async def get_event(self, event_id: int) -> EventRead:
        return _read(await self._require(event_id), local_today())

    async def _city_id(self, city_id: int | None) -> int:
        if city_id is None:
            return await self._places.default_city_id()
        if await self._cities.get_city(city_id) is None:
            raise EventNotFoundError(f"City {city_id} not found")
        return city_id

    async def _require_place(self, place_id: int) -> Place:
        place = await self._places.get_row(place_id)
        if place is None:
            raise EventNotFoundError(f"Place {place_id} not found")
        return place

    async def _performers(self, names: list[str]) -> list[dict]:
        known = {
            f.normalized_name: f.id
            for f in await self._favourites.get_favourites_of_kinds(_PERFORMER_KINDS)
            if f.state != "removed"
        }
        return [{"name": name, "favourite_id": known.get(normalize_name(name))} for name in names]

    async def add_event(self, data: EventCreate) -> EventUpsert:
        """Save a show once: the same title, city and first day returns the one already there, unchanged."""
        city_id = await self._city_id(data.city_id)
        normalized = normalize_name(data.title)
        existing = await self._repo.get_event_by_key(normalized, city_id, data.starts_on)
        if existing is not None:
            return EventUpsert(created=False, event=_read(existing, local_today()))
        if data.venue_place_id is not None:
            await self._require_place(data.venue_place_id)
        fields = data.model_dump(exclude={"performers", "city_id"})
        fields.update(city_id=city_id, normalized_title=normalized)
        if data.price_eur is not None and data.price_seen_on is None:
            fields["price_seen_on"] = local_today()
        event = await self._repo.create_event(fields, await self._performers(data.performers or []))
        logger.info("Culture event created: id=%d category=%s title=%r", event.id, event.category, event.title)
        return EventUpsert(created=True, event=_read(event, local_today()))

    async def update_event(self, event_id: int, data: EventUpdate) -> EventRead:
        event = await self._require(event_id)
        changes = data.model_dump(exclude_unset=True)
        for field in _NOT_NULL:
            if field in changes and changes[field] is None:
                raise EventValidationError(f"{field} cannot be cleared")
        starts_on = changes.get("starts_on", event.starts_on)
        ends_on = changes.get("ends_on", event.ends_on)
        if ends_on is not None and ends_on < starts_on:
            raise EventValidationError("ends_on cannot be before starts_on")
        if changes.get("show_grade") is not None and (event.visit is None or event.visit.status != "visited"):
            raise EventValidationError("Only a show you attended can be graded")
        if "city_id" in changes:
            await self._city_id(changes["city_id"])
        if changes.get("venue_place_id") is not None:
            await self._require_place(changes["venue_place_id"])
        if "title" in changes:
            changes["normalized_title"] = normalize_name(changes["title"])
        if changes.get("price_eur") is not None and "price_seen_on" not in changes:
            changes["price_seen_on"] = local_today()
        performers = None
        if "performers" in changes:
            performers = await self._performers(changes.pop("performers") or [])
        moved = self._visit_changes(event, changes)
        try:
            event = await self._repo.update_event(event, changes, performers)
        except IntegrityError as exc:
            raise EventConflictError("Another event has this title, city and first day") from exc
        # A booked show that moved takes its visit (and so its calendar entry) with it.
        if moved:
            await self._visits.update_visit(event.visit_id, VisitUpdate(**moved))
            event = await self._require(event_id)
        logger.info("Culture event updated: id=%d fields=%s", event_id, list(changes))
        return _read(event, local_today())

    @staticmethod
    def _visit_changes(event: Event, changes: dict) -> dict:
        visit = event.visit
        if event.status != "booked" or visit is None or visit.status != "planned":
            return {}
        moved = {}
        # A run keeps the performance chosen when it was booked.
        if event.ends_on is None and changes.get("ends_on") is None:
            if "starts_on" in changes and changes["starts_on"] != visit.visit_date:
                moved["visit_date"] = changes["starts_on"]
            if "start_time" in changes and changes["start_time"] != visit.visit_time:
                moved["visit_time"] = changes["start_time"]
        if changes.get("venue_place_id") not in (None, visit.place_id):
            moved["place_id"] = changes["venue_place_id"]
        return moved

    async def mark_interested(self, event_id: int) -> EventActionResult:
        event = await self._require(event_id)
        if event.status == "booked":
            raise EventConflictError("The event is already booked")
        event = await self._repo.update_event(event, {"status": "interested", "dismissed_reason": None})
        logger.info("Culture event interested: id=%d", event_id)
        clashes = []
        # A run has no chosen day yet, so there is nothing to compare.
        if event.ends_on is None:
            zone = self._zones.local_zone()
            clashes = await self._calendar.clashes(*show_span(event.starts_on, event.start_time, zone))
        return EventActionResult(event=_read(event, local_today()), clashes=clashes)

    async def dismiss(self, event_id: int, reason: str | None) -> EventRead:
        """Not interested; for a booked show it also cancels the booking (visit and calendar entry)."""
        event = await self._require(event_id)
        if event.visit is not None and event.visit.status == "visited":
            raise EventConflictError("You already attended this show")
        await self._cancel_booking(event)
        event = await self._repo.update_event(event, {"status": "dismissed", "dismissed_reason": reason})
        logger.info("Culture event dismissed: id=%d", event_id)
        return _read(event, local_today())

    async def _cancel_booking(self, event: Event) -> None:
        if event.visit_id is None or event.visit.status == "visited":
            return
        visit_id, calendar_event_id = event.visit_id, event.visit.calendar_event_id
        await self._repo.update_event(event, {"visit_id": None})
        await self._visits.delete_visit(visit_id)
        if calendar_event_id is not None:
            await self._calendar.delete(calendar_event_id)

    async def delete_event(self, event_id: int) -> None:
        """Forget the event. A show attended keeps its visit."""
        event = await self._require(event_id)
        await self._cancel_booking(event)
        await self._repo.delete_event(await self._require(event_id))
        logger.info("Culture event deleted: id=%d", event_id)

    async def _venue(self, event: Event, data: EventBook) -> Place:
        """The venue place named by the request, else the event's; a name unknown in the city is created."""
        if data.venue_place_id is not None:
            return await self._require_place(data.venue_place_id)
        if data.venue_name is None and event.venue_place is not None:
            return event.venue_place
        name = data.venue_name or event.venue_name
        if not name:
            raise EventValidationError("Booking needs a venue: give venue_name or venue_place_id")
        found = await self._places.find(name, event.city_id)
        if found is not None:
            return found
        created = await self._places.create(PlaceCreate(name=name, kind="venue", city_id=event.city_id))
        return await self._require_place(created.id)

    async def book(self, event_id: int, data: EventBook) -> EventActionResult:
        event = await self._require(event_id)
        if event.status == "booked" and event.visit_id is not None:
            raise EventConflictError("The event is already booked")
        day = data.date or (event.starts_on if event.ends_on is None else None)
        if day is None:
            raise EventValidationError(f"This runs from {event.starts_on} to {event.ends_on}: give the date booked")
        if not event.starts_on <= day <= (event.ends_on or event.starts_on):
            raise EventValidationError(f"{day} is outside the event's dates")
        start_time = data.start_time or event.start_time
        place = await self._venue(event, data)
        trip_id = await self._visits.trip_on(place.id, day)
        zone = data.timezone or await self._zones.zone_on(trip_id, day)
        # Before the show's own entry exists, so it cannot clash with itself.
        clashes = await self._calendar.clashes(*show_span(day, start_time, zone))
        calendar_event_id = await self._calendar.create(event.title, place, day, start_time, zone, event.url)
        visit = await self._visits.create_visit(VisitCreate(
            place_id=place.id, trip_id=trip_id, visit_date=day, visit_time=start_time,
            calendar_event_id=calendar_event_id,
        ))
        changes = {"status": "booked", "visit_id": visit.id, "venue_place_id": place.id, "dismissed_reason": None}
        if data.price_eur is not None:
            changes.update(price_eur=data.price_eur, price_seen_on=local_today())
        event = await self._repo.update_event(await self._require(event_id), changes)
        logger.info("Culture event booked: id=%d visit_id=%d trip_id=%s", event_id, visit.id, trip_id)
        return EventActionResult(event=_read(event, local_today()), clashes=clashes)

    async def _booked(self, event_id: int) -> Event:
        event = await self._require(event_id)
        if event.status != "booked" or event.visit is None:
            raise EventConflictError("The event is not booked")
        if event.visit.visit_date is not None and event.visit.visit_date > local_today():
            raise EventValidationError("The show has not happened yet")
        return event

    async def attend(self, event_id: int, data: EventAttend) -> EventRead:
        """Went: the visit is visited (venue grade), the show graded and the category's activity logged."""
        event = await self._booked(event_id)
        changes = {"status": "visited"}
        if data.venue_grade is not None:
            changes["grade"] = data.venue_grade
        await self._visits.update_visit(event.visit_id, VisitUpdate(**changes))
        event = await self._require(event_id)
        if data.show_grade is not None:
            event = await self._repo.update_event(event, {"show_grade": data.show_grade})
        await self._log_activity(event)
        logger.info("Culture event attended: id=%d", event_id)
        return _read(await self._require(event_id), local_today())

    async def miss(self, event_id: int) -> EventRead:
        event = await self._booked(event_id)
        if event.visit.status == "visited":
            raise EventConflictError("You already marked this show as attended")
        await self._visits.update_visit(event.visit_id, VisitUpdate(status="missed"))
        logger.info("Culture event missed: id=%d", event_id)
        return _read(await self._require(event_id), local_today())

    async def log_pending_attendance(self) -> None:
        """Log the activity of shows whose visit was marked visited from travel."""
        since = local_today() - timedelta(days=_ACTIVITY_BACKFILL_DAYS)
        for event in await self._repo.get_unlogged_attended(since):
            await self._log_activity(event)

    async def _log_activity(self, event: Event) -> None:
        """Log the category's activity at the show's time, once (`activity_log_id` remembers it)."""
        if event.activity_log_id is not None or event.visit is None or event.visit.visit_date is None:
            return
        settings = await self._settings.get()
        name = parse_category_activities(settings.category_activities).get(event.category)
        if name is None:
            return
        found = await self._activities.get_activities(ActivityFilters(q=name, limit=500))
        activity = next((a for a in found if a.title.casefold() == name.casefold()), None)
        if activity is None:
            logger.warning("Culture activity not logged: no activity called %r (event_id=%d)", name, event.id)
            return
        shown_at = datetime.combine(event.visit.visit_date, event.visit.visit_time or _DEFAULT_SHOW_TIME)
        log = await self._activities.log(
            activity.id, ActivityLogCreate(done_at=min(shown_at, local_naive_now()), note=event.title)
        )
        if log is not None:
            await self._repo.update_event(await self._require(event.id), {"activity_log_id": log.id})
