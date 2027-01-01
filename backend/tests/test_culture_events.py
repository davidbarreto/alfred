from datetime import date, datetime, time, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from freezegun import freeze_time
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.assistant.commands.handlers.show import ShowServices, handle_show
from app.assistant.commands.resolver import _resolve_fragment
from app.features.culture.events.calendar import ShowCalendar, show_span
from app.features.culture.events.repository import EventRepository
from app.features.culture.events.schemas import (
    EventAttend, EventBook, EventCreate, EventFilters, EventRead, EventUpdate,
)
from app.features.culture.events.service import (
    EventConflictError, EventNotFoundError, EventService, EventValidationError,
)
from app.features.culture.settings.schemas import CultureSettingsRead
from app.features.travel.visits.repository import VisitRepository
from app.features.travel.visits.schemas import VisitFilters

AUTH = {"Authorization": "Bearer test-api-token"}
NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)
CITY = SimpleNamespace(id=7, name="Exampleville", country=SimpleNamespace(id=1, name="Exampleland", code="EX"))


def _venue(**kw):
    base = dict(id=30, name="Example Hall", address=None, maps_url=None, latitude=None, longitude=None, city=CITY)
    base.update(kw)
    return SimpleNamespace(**base)


def _visit(**kw):
    base = dict(
        id=50, place_id=30, status="planned", visit_date=date(2027, 3, 10), visit_time=time(21, 0), grade=None,
        trip_id=None, trip_name=None, calendar_event_id=90,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _event(**kw):
    base = dict(
        id=1, category="concert", title="The Examples live", city=CITY, city_id=7, venue_place_id=None,
        venue_place=None, venue_name="Example Hall", starts_on=date(2027, 3, 10), start_time=time(21, 0),
        ends_on=None, on_sale_at=None, book_by=None, price_eur=None, price_seen_on=None, url=None, source="manual",
        reason=None, status="new", dismissed_reason=None, show_grade=None, performers=[], visit_id=None, visit=None,
        activity_log_id=None, created_at=NOW, updated_at=NOW,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _booked(visit=None, **kw):
    visit = visit or _visit()
    return _event(status="booked", visit=visit, visit_id=visit.id, venue_place=_venue(), venue_place_id=30, **kw)


def _service(event=None, settings=None):
    service = EventService(
        AsyncMock(), places=AsyncMock(), visits=AsyncMock(), calendar=AsyncMock(), zones=MagicMock(),
        activities=AsyncMock(),
    )
    service._repo = AsyncMock()
    service._repo.get_event.return_value = event
    service._repo.get_event_by_key.return_value = None
    service._favourites = AsyncMock()
    service._favourites.get_favourites_of_kinds.return_value = []
    service._cities = AsyncMock()
    service._settings = AsyncMock()
    service._settings.get.return_value = settings or CultureSettingsRead()

    async def update(row, changes, performers=None):
        for key, value in changes.items():
            setattr(row, key, value)
        if key_is_unlinked(changes):
            row.visit = None
        return row

    def key_is_unlinked(changes):
        return "visit_id" in changes and changes["visit_id"] is None

    service._repo.update_event.side_effect = update
    service._places.default_city_id.return_value = 7
    service._places.get_row.return_value = _venue()
    service._places.find.return_value = _venue()
    service._calendar.clashes.return_value = []
    service._calendar.create.return_value = 90
    service._visits.trip_on.return_value = None
    service._visits.create_visit.return_value = SimpleNamespace(id=50)
    service._zones.zone_on = AsyncMock(return_value="Europe/Lisbon")
    service._zones.local_zone.return_value = "Europe/Lisbon"
    return service


class TestSchemas:
    def test_only_web_links_are_stored(self):
        with pytest.raises(ValidationError):
            EventCreate(category="concert", title="x", starts_on=date(2027, 1, 2), url="javascript:alert(1)")

    def test_a_run_cannot_end_before_it_starts(self):
        with pytest.raises(ValidationError):
            EventCreate(category="theatre", title="x", starts_on=date(2027, 1, 2), ends_on=date(2027, 1, 1))

    def test_unknown_timezone_is_refused(self):
        with pytest.raises(ValidationError):
            EventBook(timezone="Europe/Nowhere")

    def test_a_show_cannot_be_added_as_booked(self):
        with pytest.raises(ValidationError):
            EventCreate(category="concert", title="x", starts_on=date(2027, 1, 2), status="booked")


class TestAdd:
    async def test_defaults_to_the_home_city_and_dates_the_price(self):
        service = _service()
        service._repo.create_event.return_value = _event()
        service._favourites.get_favourites_of_kinds.return_value = [
            SimpleNamespace(id=4, normalized_name="the examples", state="confirmed"),
        ]
        with freeze_time("2027-01-05 12:00:00"):
            result = await service.add_event(EventCreate(
                category="concert", title="  The  Examples live ", starts_on=date(2027, 3, 10),
                price_eur=Decimal("25"), performers=["The Examples", "Unknown Act"],
            ))
        assert result.created
        fields, performers = service._repo.create_event.await_args.args
        assert fields["city_id"] == 7 and fields["title"] == "The Examples live"
        assert fields["normalized_title"] == "the examples live" and fields["price_seen_on"] == date(2027, 1, 5)
        assert performers == [
            {"name": "The Examples", "favourite_id": 4}, {"name": "Unknown Act", "favourite_id": None},
        ]

    async def test_the_same_show_is_returned_unchanged(self):
        service = _service()
        service._repo.get_event_by_key.return_value = _event(status="dismissed")
        result = await service.add_event(EventCreate(
            category="concert", title="The Examples LIVE", starts_on=date(2027, 3, 10), status="interested",
        ))
        assert not result.created and result.event.status == "dismissed"
        service._repo.create_event.assert_not_awaited()


class TestBook:
    async def test_makes_one_calendar_entry_and_hands_it_to_the_visit(self):
        event = _event(url="https://example.com/show")
        service = _service(event)
        service._calendar.clashes.return_value = ["Dinner (20:00)"]
        result = await service.book(1, EventBook(price_eur=Decimal("40")))
        assert result.clashes == ["Dinner (20:00)"]
        service._calendar.create.assert_awaited_once()
        visit = service._visits.create_visit.await_args.args[0]
        assert (visit.place_id, visit.calendar_event_id, visit.status) == (30, 90, "planned")
        assert (visit.visit_date, visit.visit_time) == (date(2027, 3, 10), time(21, 0))
        assert event.status == "booked" and event.visit_id == 50 and event.price_eur == Decimal("40")

    async def test_links_the_trip_running_that_day_and_uses_its_zone(self):
        service = _service(_event())
        service._visits.trip_on.return_value = 12
        service._zones.zone_on = AsyncMock(return_value="Europe/Madrid")
        await service.book(1, EventBook())
        assert service._visits.create_visit.await_args.args[0].trip_id == 12
        assert service._calendar.create.await_args.args[4] == "Europe/Madrid"

    async def test_an_unknown_venue_is_created_as_a_venue(self):
        service = _service(_event())
        service._places.find.return_value = None
        service._places.create.return_value = SimpleNamespace(id=31)
        await service.book(1, EventBook(venue_name="New Room"))
        created = service._places.create.await_args.args[0]
        assert (created.name, created.kind, created.city_id) == ("New Room", "venue", 7)

    async def test_needs_a_venue(self):
        service = _service(_event(venue_name=None))
        with pytest.raises(EventValidationError, match="venue"):
            await service.book(1, EventBook())

    async def test_a_run_needs_a_date_inside_it(self):
        service = _service(_event(ends_on=date(2027, 3, 20)))
        with pytest.raises(EventValidationError, match="give the date"):
            await service.book(1, EventBook())
        with pytest.raises(EventValidationError, match="outside"):
            await service.book(1, EventBook(date=date(2027, 3, 21)))
        await service.book(1, EventBook(date=date(2027, 3, 15)))
        assert service._visits.create_visit.await_args.args[0].visit_date == date(2027, 3, 15)

    async def test_cannot_book_twice(self):
        service = _service(_booked())
        with pytest.raises(EventConflictError):
            await service.book(1, EventBook())
        service._visits.create_visit.assert_not_awaited()


class TestDismissAndUpdate:
    async def test_dismissing_a_booked_show_removes_its_visit_and_calendar_entry(self):
        event = _booked()
        service = _service(event)
        result = await service.dismiss(1, "cancelled")
        service._visits.delete_visit.assert_awaited_once_with(50)
        service._calendar.delete.assert_awaited_once_with(90)
        assert result.status == "dismissed" and event.dismissed_reason == "cancelled"

    async def test_an_attended_show_cannot_be_dismissed(self):
        service = _service(_booked(_visit(status="visited")))
        with pytest.raises(EventConflictError):
            await service.dismiss(1, None)
        service._visits.delete_visit.assert_not_awaited()

    async def test_moving_a_booked_show_moves_its_visit(self):
        service = _service(_booked())
        await service.update_event(1, EventUpdate(starts_on=date(2027, 3, 12), start_time=time(22, 0)))
        visit_id, changes = service._visits.update_visit.await_args.args
        assert visit_id == 50
        assert changes.model_dump(exclude_unset=True) == {"visit_date": date(2027, 3, 12), "visit_time": time(22, 0)}

    async def test_only_an_attended_show_is_graded(self):
        service = _service(_booked())
        with pytest.raises(EventValidationError):
            await service.update_event(1, EventUpdate(show_grade=4))

    async def test_unknown_event(self):
        with pytest.raises(EventNotFoundError):
            await _service(None).get_event(9)


class TestAttend:
    def _activities(self, service):
        service._activities.get_activities.return_value = [SimpleNamespace(id=3, title="Concerts")]
        service._activities.log.return_value = SimpleNamespace(id=77)

    @freeze_time("2027-03-11 12:00:00")
    async def test_marks_the_visit_grades_the_show_and_logs_the_activity(self):
        visit = _visit()
        event = _booked(visit)
        service = _service(event, CultureSettingsRead(category_activities="concert: concerts"))
        self._activities(service)

        async def visited(visit_id, changes):
            visit.status, visit.grade = changes.status, changes.grade

        service._visits.update_visit.side_effect = visited
        result = await service.attend(1, EventAttend(show_grade=5, venue_grade=4))
        assert (result.outcome, result.show_grade, result.venue_grade) == ("attended", 5, 4)
        activity_id, log = service._activities.log.await_args.args
        assert activity_id == 3 and log.done_at == datetime(2027, 3, 10, 21, 0) and log.note == event.title
        assert event.activity_log_id == 77

    async def test_the_activity_is_logged_only_once(self):
        service = _service(settings=CultureSettingsRead(category_activities="concert: Concerts"))
        service._repo.get_unlogged_attended.return_value = []
        await service._log_activity(_booked(_visit(status="visited"), activity_log_id=5))
        service._activities.log.assert_not_awaited()

    @freeze_time("2027-03-09 12:00:00")
    async def test_not_before_the_show(self):
        service = _service(_booked())
        with pytest.raises(EventValidationError, match="not happened"):
            await service.attend(1, EventAttend())
        service._visits.update_visit.assert_not_awaited()

    @freeze_time("2027-03-11 12:00:00")
    async def test_miss_marks_the_visit_missed(self):
        service = _service(_booked())
        await service.miss(1)
        assert service._visits.update_visit.await_args.args[1].status == "missed"

    async def test_needs_a_booking(self):
        with pytest.raises(EventConflictError):
            await _service(_event()).miss(1)


class TestOutcome:
    @pytest.mark.parametrize("status,day,expected", [
        ("planned", date(2027, 3, 10), "upcoming"), ("planned", date(2027, 2, 1), "ask"),
        ("visited", date(2027, 2, 1), "attended"), ("missed", date(2027, 2, 1), "missed"),
    ])
    @freeze_time("2027-03-01 12:00:00")
    async def test_read_from_the_visit(self, status, day, expected):
        read = await _service(_booked(_visit(status=status, visit_date=day))).get_event(1)
        assert read.outcome == expected


class TestCalendar:
    def test_a_show_abroad_is_compared_in_local_time(self):
        start, _ = show_span(date(2027, 3, 10), time(21, 0), "Europe/Madrid")
        assert start == datetime(2027, 3, 10, 20, 0)

    async def test_no_time_makes_an_all_day_entry(self):
        events = AsyncMock()
        events.create_event.return_value = SimpleNamespace(id=5)
        calendar = ShowCalendar(AsyncMock(return_value=events))
        assert await calendar.create("T", _venue(), date(2027, 3, 10), None, "Europe/Lisbon", None) == 5
        created = events.create_event.await_args.args[0]
        assert created.all_day and created.end_datetime == created.start_datetime == datetime(2027, 3, 10)

    async def test_a_calendar_failure_does_not_stop_the_booking(self):
        calendar = ShowCalendar(AsyncMock(side_effect=RuntimeError("no token")))
        assert await calendar.create("T", _venue(), date(2027, 3, 10), None, "Europe/Lisbon", None) is None
        assert await calendar.clashes(datetime(2027, 3, 10), datetime(2027, 3, 11)) == []

    async def test_clashes_skip_itself_and_free_events(self):
        events = AsyncMock()
        events.get_events.return_value = [
            SimpleNamespace(id=1, title="Own", availability=None, all_day=False, start_datetime=datetime(2027, 3, 10, 21)),
            SimpleNamespace(id=2, title="Free", availability="free", all_day=True, start_datetime=datetime(2027, 3, 10)),
            SimpleNamespace(id=3, title="Dinner", availability=None, all_day=False, start_datetime=datetime(2027, 3, 10, 20)),
        ]
        calendar = ShowCalendar(AsyncMock(return_value=events))
        found = await calendar.clashes(datetime(2027, 3, 10, 21), datetime(2027, 3, 10, 23), ignore_event_id=1)
        assert found == ["Dinner (20:00)"]


def _compiled(stmt) -> str:
    return str(stmt.compile(dialect=postgresql.dialect()))


async def _statement(call) -> str:
    session = AsyncMock()
    session.scalars.return_value = MagicMock()
    await call(session)
    return _compiled(session.scalars.await_args.args[0])


class TestWishlistLeavesOutShows:
    async def test_wishlist_in_cities(self):
        sql = await _statement(lambda s: VisitRepository(s).get_wishlist_in_cities(["Exampleville"]))
        assert "culture.events" in sql

    async def test_visits_with_no_trip(self):
        sql = await _statement(lambda s: VisitRepository(s).get_visits(VisitFilters(no_trip=True)))
        assert "culture.events" in sql and "travel.visits.status !=" in sql

    async def test_other_visit_lists_are_untouched(self):
        sql = await _statement(lambda s: VisitRepository(s).get_visits(VisitFilters(trip_id=1)))
        assert "culture" not in sql


class TestRepositorySql:
    async def test_the_filters_compile(self):
        filters = EventFilters(
            status="active", category="concert", city="Exampleville", date_from=date(2027, 1, 1),
            date_to=date(2027, 2, 1), past=False, outcome="ask", on_sale_soon=True,
        )
        sql = await _statement(
            lambda s: EventRepository(s).get_events(filters, date(2027, 1, 1), datetime(2027, 1, 1, 12))
        )
        assert "coalesce" in sql and "on_sale_at" in sql


class TestRoutes:
    def _client(self, app, client, service):
        from app.dependencies import get_culture_event_service
        app.dependency_overrides[get_culture_event_service] = lambda: service
        return client

    @pytest.fixture(autouse=True)
    def _clear(self, app):
        yield
        app.dependency_overrides.clear()

    def test_add_answers_200_when_it_exists(self, app, client):
        service = AsyncMock()
        read = EventRead.model_validate(
            {**vars(_event()), "city": {"id": 7, "name": "Exampleville", "country": vars(CITY.country)}}
        )
        service.add_event.return_value = SimpleNamespace(created=False, event=read)
        body = {"category": "concert", "title": "x", "starts_on": "2027-03-10"}
        response = self._client(app, client, service).post("/culture/events", json=body, headers=AUTH)
        assert response.status_code == 200

    @pytest.mark.parametrize("error,code", [
        (EventNotFoundError("x"), 404), (EventConflictError("x"), 409), (EventValidationError("x"), 422),
    ])
    def test_errors_map_to_statuses(self, app, client, error, code):
        service = AsyncMock()
        service.book.side_effect = error
        response = self._client(app, client, service).post("/culture/events/1/book", json={}, headers=AUTH)
        assert response.status_code == code

    def test_requires_auth(self, client):
        assert client.get("/culture/events").status_code == 403


def _services():
    return ShowServices(events=AsyncMock(), budget=AsyncMock(), cities=AsyncMock())


class TestCommand:
    def test_the_title_is_stored_as_written(self):
        command = _resolve_fragment("/showadd", ["Tomorrow", "Never", "Comes", "--category", "theatre"])
        assert command.args["title"] == "Tomorrow Never Comes" and command.args["category"] == "theatre"

    async def test_add_maps_the_flags(self):
        services = _services()
        services.events.add_event.return_value = MagicMock()
        await handle_show("add", {
            "title": "Carmen", "category": "Opera", "date": "2027-04-01", "time": "20:00", "price": "30",
            "performers": "A Singer, A Conductor", "source": "scout",
        }, services)
        data = services.events.add_event.await_args.args[0]
        assert (data.category, data.starts_on, data.start_time) == ("opera", date(2027, 4, 1), time(20, 0))
        assert data.performers == ["A Singer", "A Conductor"] and data.source == "scout"

    async def test_add_needs_a_category_and_date(self):
        with pytest.raises(HTTPException) as exc:
            await handle_show("add", {"title": "Carmen"}, _services())
        assert exc.value.status_code == 400

    async def test_list_defaults_to_everything_not_dismissed(self):
        services = _services()
        services.events.get_events.return_value = []
        await handle_show("list", {}, services)
        assert services.events.get_events.await_args.args[0].status == "active"
        await handle_show("list", {"outcome": "ask"}, services)
        filters = services.events.get_events.await_args.args[0]
        assert (filters.status, filters.outcome) == ("booked", "ask")

    async def test_a_bad_status_is_refused(self):
        with pytest.raises(HTTPException) as exc:
            await handle_show("list", {"status": "sold"}, _services())
        assert exc.value.status_code == 400

    async def test_conflicts_become_409(self):
        services = _services()
        services.events.book.side_effect = EventConflictError("already")
        with pytest.raises(HTTPException) as exc:
            await handle_show("book", {"id": "1"}, services)
        assert exc.value.status_code == 409
