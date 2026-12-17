from datetime import date, datetime, time, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from freezegun import freeze_time
from pydantic import ValidationError

from app.features.travel.checklist.schemas import ChecklistItemWrite, ChecklistTemplateUpdate
from app.features.travel.checklist.service import ChecklistService
from app.features.travel.checklist.template import DEFAULT_ITEMS
from app.features.travel.errors import TravelNotFoundError


@pytest.fixture
def service():
    svc = ChecklistService(AsyncMock(), AsyncMock())
    svc._settings = AsyncMock()
    svc._trips = AsyncMock()
    svc._task_repo = AsyncMock()
    svc._legs = AsyncMock()
    svc._legs.get_legs.return_value = []
    svc._stays = AsyncMock()
    svc._stays.get_stays.return_value = []
    svc._visits = AsyncMock()
    svc._visits.get_visits.return_value = []
    svc._settings.get_value.return_value = "1"
    svc._settings.list_values.return_value = {}
    return svc


class TestSeeding:
    async def test_defaults_are_written_once_with_a_marker(self, service):
        service._settings.get_value.return_value = None

        await service.get_template()

        written = {c.args[0]: c.args[1] for c in service._settings.set_value.await_args_list}
        assert written["travel.checklist.start.passport-validity"] == "-60"
        assert written["travel.checklist.end.unpack-and-laundry"] == "1"
        assert written["travel.checklist_seeded"] == "1"
        assert len(written) == len(DEFAULT_ITEMS) + 1

    async def test_an_emptied_list_is_not_reseeded(self, service):
        assert (await service.get_template()).items == []
        service._settings.set_value.assert_not_awaited()


class TestReplace:
    async def test_writes_new_and_changed_items_and_deletes_missing_ones(self, service):
        service._settings.list_values.side_effect = [
            {"travel.checklist.start.currency": "-14", "travel.checklist.start.plug-adapter": "-7"},
            {"travel.checklist.start.currency": "-10", "travel.checklist.end.send-photos": "3"},
        ]

        result = await service.replace_template([
            ChecklistItemWrite(anchor="start", name="currency", offset_days=-10),
            ChecklistItemWrite(anchor="end", name="send-photos", offset_days=3),
        ])

        service._settings.delete_value.assert_awaited_once_with("travel.checklist.start.plug-adapter")
        written = [c.args for c in service._settings.set_value.await_args_list]
        assert written == [("travel.checklist.start.currency", "-10"), ("travel.checklist.end.send-photos", "3")]
        assert [(i.name, i.title, i.offset_days) for i in result.items] == [
            ("currency", "currency", -10), ("send-photos", "send photos", 3),
        ]

    async def test_moving_an_item_to_the_other_anchor_replaces_its_key(self, service):
        service._settings.list_values.return_value = {"travel.checklist.start.currency": "-14"}

        await service.replace_template([ChecklistItemWrite(anchor="end", name="currency", offset_days=1)])

        service._settings.delete_value.assert_awaited_once_with("travel.checklist.start.currency")
        service._settings.set_value.assert_awaited_once_with("travel.checklist.end.currency", "1")

    async def test_unchanged_items_are_not_rewritten(self, service):
        service._settings.list_values.return_value = {"travel.checklist.start.currency": "-14"}

        await service.replace_template([ChecklistItemWrite(anchor="start", name="currency", offset_days=-14)])

        service._settings.set_value.assert_not_awaited()
        service._settings.delete_value.assert_not_awaited()

    async def test_an_unseeded_template_is_seeded_before_it_is_replaced(self, service):
        service._settings.get_value.return_value = None

        await service.replace_template([])

        assert ("travel.checklist_seeded", "1") in [c.args for c in service._settings.set_value.await_args_list]
        assert service._settings.delete_value.await_count == 0  # list_values is mocked empty


class TestTemplateSchema:
    def test_names_are_unique_across_both_anchors(self):
        with pytest.raises(ValidationError, match="unique"):
            ChecklistTemplateUpdate(items=[
                {"anchor": "start", "name": "currency", "offset_days": -14},
                {"anchor": "end", "name": "currency", "offset_days": 1},
            ])

    @pytest.mark.parametrize("item", [
        {"anchor": "middle", "name": "x", "offset_days": 1},
        {"anchor": "start", "name": "Has Space", "offset_days": 1},
        {"anchor": "start", "name": "x", "offset_days": 5000},
    ])
    def test_invalid_anchor_name_or_offset_is_rejected(self, item):
        with pytest.raises(ValidationError):
            ChecklistTemplateUpdate(items=[item])

    def test_items_are_required(self):
        with pytest.raises(ValidationError):
            ChecklistTemplateUpdate()


class TestGenerate:
    @freeze_time("2026-11-12 10:00:00")
    async def test_creates_a_task_per_item_due_at_its_offset(self, service):
        service._settings.list_values.return_value = {
            "travel.checklist.start.plug-adapter": "-7", "travel.checklist.end.send-photos": "3",
        }
        service._trips.get_trip.return_value = MagicMock(
            start_date=date(2026, 12, 17), end_date=date(2026, 12, 29)
        )
        service._trips.get_trip.return_value.name = "Christmas 2026"
        service._tasks.get_tasks.return_value = []

        result = await service.generate(1)

        assert result.created == ["Plug adapter (Christmas 2026)", "Send photos (Christmas 2026)"]
        deadlines = [c.args[0].deadline.date() for c in service._tasks.create_task.await_args_list]
        assert deadlines == [date(2026, 12, 10), date(2027, 1, 1)]
        assert {c.args[0].priority for c in service._tasks.create_task.await_args_list} == {"MEDIUM"}

    @freeze_time("2026-11-12 10:00:00")
    async def test_skips_an_item_whose_task_exists(self, service):
        service._settings.list_values.return_value = {"travel.checklist.start.currency": "-14"}
        service._trips.get_trip.return_value = MagicMock(start_date=date(2026, 12, 17), end_date=date(2026, 12, 29))
        service._trips.get_trip.return_value.name = "Christmas 2026"
        existing = MagicMock()
        existing.title = "Currency (Christmas 2026)"
        service._tasks.get_tasks.return_value = [existing]

        result = await service.generate(1)

        assert result.skipped == ["Currency (Christmas 2026)"]
        service._tasks.create_task.assert_not_awaited()

    async def test_unknown_trip_is_not_found(self, service):
        service._trips.get_trip.return_value = None
        with pytest.raises(TravelNotFoundError):
            await service.generate(9)


class TestIsPending:
    async def test_pending_when_the_template_has_items_and_no_task_exists(self, service):
        service._settings.list_values.return_value = {"travel.checklist.start.currency": "-14"}
        service._task_repo.get_tasks.return_value = []
        assert await service.is_pending("Christmas 2026", True, False, set()) is True

    async def test_not_pending_once_a_task_for_the_trip_exists(self, service):
        service._settings.list_values.return_value = {"travel.checklist.start.currency": "-14"}
        existing = MagicMock()
        existing.title = "Currency (Christmas 2026)"
        service._task_repo.get_tasks.return_value = [existing]
        assert await service.is_pending("Christmas 2026", True, False, set()) is False

    async def test_not_pending_with_an_empty_template(self, service):
        assert await service.is_pending("Christmas 2026", True, False, set()) is False
        service._task_repo.get_tasks.assert_not_awaited()

    async def test_flight_items_alone_are_not_pending_without_flights(self, service):
        service._settings.list_values.return_value = {"travel.checklist.flight.online-check-in": "-1"}
        assert await service.is_pending("Winter trip", False, False, set()) is False
        service._task_repo.get_tasks.return_value = []
        assert await service.is_pending("Winter trip", True, False, set()) is True


def _leg(departs: datetime, number: str | None = "XX 12", mode: str = "flight", carrier: str | None = "Example Air"):
    return MagicMock(
        mode=mode, departs_at=departs.replace(tzinfo=timezone.utc), number=number, carrier=carrier,
        origin="Alpha", destination="Beta",
    )


def _winter_trip(service):
    service._settings.list_values.return_value = {"travel.checklist.flight.online-check-in": "-1"}
    trip = MagicMock(start_date=date(2030, 1, 10), end_date=date(2030, 1, 20))
    trip.name = "Winter trip"
    service._trips.get_trip.return_value = trip
    service._tasks.get_tasks.return_value = []


@pytest.fixture
def utc_home():
    with patch("app.features.travel.checklist.service.local_timezone", return_value=ZoneInfo("UTC")), patch(
        "app.features.travel.checklist.service.local_naive_now", return_value=datetime(2030, 1, 12, 10, 0)
    ):
        yield


@pytest.mark.usefixtures("utc_home")
class TestGenerateFlights:
    async def test_one_task_per_flight_still_to_depart_due_a_day_before_it(self, service):
        _winter_trip(service)
        service._legs.get_legs.return_value = [
            _leg(datetime(2030, 1, 18, 17, 0), number=None),
            _leg(datetime(2030, 1, 15, 9, 30)),
            _leg(datetime(2030, 1, 16, 9, 0), mode="train"),
            _leg(datetime(2030, 1, 11, 9, 0), number="XX 1"),
        ]

        result = await service.generate(1)

        assert result.created == [
            "Online check in XX 12 Alpha → Beta (Winter trip)",
            "Online check in Example Air Alpha → Beta (Winter trip)",
        ]
        deadlines = [c.args[0].deadline for c in service._tasks.create_task.await_args_list]
        assert deadlines == [datetime(2030, 1, 14, 9, 30), datetime(2030, 1, 17, 17, 0)]

    async def test_an_opening_already_past_is_due_today_but_never_after_departure(self, service):
        _winter_trip(service)
        service._legs.get_legs.return_value = [
            _leg(datetime(2030, 1, 12, 17, 0), number="XX 1"), _leg(datetime(2030, 1, 13, 7, 0), number="XX 2"),
        ]

        await service.generate(1)

        deadlines = [c.args[0].deadline for c in service._tasks.create_task.await_args_list]
        assert deadlines == [datetime(2030, 1, 12, 17, 0), datetime(2030, 1, 12, 23, 59)]

    async def test_an_existing_flight_task_is_skipped(self, service):
        _winter_trip(service)
        service._legs.get_legs.return_value = [_leg(datetime(2030, 1, 15, 9, 30))]
        existing = MagicMock()
        existing.title = "Online check in XX 12 Alpha → Beta (Winter trip)"
        service._tasks.get_tasks.return_value = [existing]

        assert (await service.generate(1)).skipped == [existing.title]
        service._tasks.create_task.assert_not_awaited()


    async def test_stay_and_visit_items_are_pending_only_with_something_to_apply_to(self, service):
        service._settings.list_values.return_value = {
            "travel.checklist.stay.hotel-check-in": "-1", "travel.checklist.visit.buy-tickets": "-14:museum",
        }
        service._task_repo.get_tasks.return_value = []
        assert await service.is_pending("Winter trip", True, False, {"cafe"}) is False
        assert await service.is_pending("Winter trip", False, True, set()) is True
        assert await service.is_pending("Winter trip", False, False, {"museum"}) is True


def _place(name: str, kind: str = "hotel"):
    place = MagicMock(kind=kind)
    place.name = name
    return place


def _visit(name: str, kind: str, day: date, at: time | None = None):
    return MagicMock(place=_place(name, kind), visit_date=day, visit_time=at)


@pytest.mark.usefixtures("utc_home")
class TestGenerateStaysAndVisits:
    async def test_one_task_per_stay_still_to_check_in(self, service):
        _winter_trip(service)
        service._settings.list_values.return_value = {"travel.checklist.stay.hotel-check-in": "-1"}
        service._stays.get_stays.return_value = [
            MagicMock(place=_place("Old Inn"), check_in_at=datetime(2030, 1, 10, 15, 0, tzinfo=timezone.utc)),
            MagicMock(place=_place("Sea Hotel"), check_in_at=datetime(2030, 1, 15, 15, 0, tzinfo=timezone.utc)),
        ]

        result = await service.generate(1)

        assert result.created == ["Hotel check in Sea Hotel (Winter trip)"]
        assert service._tasks.create_task.await_args.args[0].deadline == datetime(2030, 1, 14, 15, 0)

    async def test_visit_items_apply_to_planned_visits_of_their_kinds(self, service):
        _winter_trip(service)
        service._settings.list_values.return_value = {
            "travel.checklist.visit.buy-tickets": "-2:museum,venue", "travel.checklist.visit.book-table": "0:restaurant",
        }
        service._visits.get_visits.return_value = [
            _visit("City Museum", "museum", date(2030, 1, 18)),
            _visit("Corner Cafe", "cafe", date(2030, 1, 18)),
            _visit("Harbour Grill", "restaurant", date(2030, 1, 16), time(20, 0)),
            _visit("Early Grill", "restaurant", date(2030, 1, 12), time(9, 0)),
        ]

        result = await service.generate(1)

        deadlines = dict(zip(result.created, [c.args[0].deadline for c in service._tasks.create_task.await_args_list]))
        assert deadlines == {
            "Buy tickets City Museum (Winter trip)": datetime(2030, 1, 16, 23, 59),
            "Book table Harbour Grill (Winter trip)": datetime(2030, 1, 16, 20, 0),
        }
        filters = service._visits.get_visits.await_args.args[0]
        assert (filters.trip_id, filters.status, filters.date_from) == (1, "planned", date(2030, 1, 12))


class TestVisitKinds:
    async def test_kinds_are_stored_with_the_offset_and_read_back(self, service):
        service._settings.list_values.side_effect = [{}, {"travel.checklist.visit.buy-tickets": "-14:museum,venue"}]

        result = await service.replace_template(
            [ChecklistItemWrite(anchor="visit", name="buy-tickets", offset_days=-14, kinds=["museum", "venue"])]
        )

        service._settings.set_value.assert_awaited_once_with("travel.checklist.visit.buy-tickets", "-14:museum,venue")
        assert result.items[0].kinds == ["museum", "venue"]

    async def test_a_stored_visit_item_without_a_known_kind_is_ignored(self, service):
        service._settings.list_values.return_value = {"travel.checklist.visit.buy-tickets": "-14:castle"}
        assert (await service.get_template()).items == []

    @pytest.mark.parametrize("item", [
        {"anchor": "visit", "name": "x", "offset_days": -1},
        {"anchor": "visit", "name": "x", "offset_days": -1, "kinds": ["castle"]},
        {"anchor": "stay", "name": "x", "offset_days": -1, "kinds": ["museum"]},
    ])
    def test_kinds_are_required_for_visits_only(self, item):
        with pytest.raises(ValidationError):
            ChecklistItemWrite(**item)
