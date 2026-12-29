import json
from datetime import date, datetime, time, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from travel_city_helpers import city_ref
from app.features.travel.transaction_links.schemas import ApplyTripTagsItem, ApplyTripTagsResult
from app.assistant.commands.handlers.travel import TravelServices, handle_travel
from app.features.travel.errors import TravelConflictError, TravelNotFoundError
from app.features.travel.ideas.schemas import IdeaRead, PriceFigures, PriceRead
from app.features.travel.trips.forecast import CityForecast, ForecastDay, TripForecast
from app.features.travel.legs.schemas import LegCreate, LegRead, LegUpdate
from app.features.travel.places.schemas import TravelPlaceCreate, TravelPlaceRead
from app.features.location.errors import LocationConflictError
from app.features.travel.stays.schemas import StayCreate, StayRead
from app.features.travel.travelers.schemas import TravelerCreate, TravelerRead, TravelerUpdate
from app.features.travel.transaction_links.schemas import Cost, LinkedTransactions, TripCosts
from app.features.travel.transaction_links.service import TransferNotLinkableError
from app.features.travel.trips.schemas import TripCreate, TripDetail, TripRead
from app.features.travel.visits.schemas import VisitPlace, VisitRead

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _trip(id=1, name="Example trip", **kw):
    return TripRead(
        id=id, name=name, start_date=date(2031, 12, 17), end_date=date(2031, 12, 24), travelers=None, preferences=None,
        checklist_note_id=None, notes=None, default_tag_names=None, tags=["Family"], created_at=NOW, updated_at=NOW, **kw,
    )


def _place(id=3, name="Hotel Example", kind="hotel", **kw):
    base = dict(id=id, kind=kind, name=name, city=city_ref("Lisbon"), maps_url=None, latitude=None, longitude=None, address=None,
                notes=None, tags=[], grade=None, grade_count=0, created_at=NOW, updated_at=NOW)
    base.update(kw)
    return TravelPlaceRead(**base)


def _leg(id=1):
    return LegRead(
        id=id, trip_id=1, mode="flight", origin="Alpha", destination="Beta", origin_code=None, destination_code=None,
        departs_at=datetime(2031, 12, 17, 6, tzinfo=timezone.utc), arrives_at=datetime(2031, 12, 17, 9, tzinfo=timezone.utc),
        departs_tz="UTC", arrives_tz="Europe/Stockholm", carrier="XX", number="12", booking_ref=None, booking_url=None,
        seat=None, notes=None, created_at=NOW, updated_at=NOW,
    )


def _stay(id=7):
    return StayRead(
        id=id, trip_id=1, place_id=3, place=_place(), check_in_at=datetime(2031, 12, 18, 14, tzinfo=timezone.utc),
        check_out_at=datetime(2031, 12, 20, 10, tzinfo=timezone.utc), timezone="UTC", booking_ref=None, booking_url=None,
        notes=None, grade=None, created_at=NOW, updated_at=NOW,
    )


def _visit(id=11, status="planned", grade=None):
    return VisitRead(
        id=id, place_id=3, place=VisitPlace(id=3, kind="museum", name="Museum Example", city=city_ref("Lisbon"), maps_url=None, latitude=None, longitude=None),
        trip_id=1, trip_name="Example trip", status=status, visit_date=date(2031, 12, 18), visit_time=time(10, 0), notes=None,
        grade=grade, created_at=NOW, updated_at=NOW,
    )


@pytest.fixture
def services():
    s = TravelServices(
        trips=AsyncMock(), legs=AsyncMock(), stays=AsyncMock(), travelers=AsyncMock(), places=AsyncMock(), visits=AsyncMock(),
        links=AsyncMock(), default_tags=AsyncMock(), recap=AsyncMock(), forecast=AsyncMock(), base_places=AsyncMock(), cities=AsyncMock(),
        insights=AsyncMock(), snooze=AsyncMock(), ideas=AsyncMock(),
    )
    s.base_places.find.return_value = None
    s.cities.get_cities.return_value = []
    return s


_LISBON = SimpleNamespace(id=2, name="Lisbon", country=SimpleNamespace(name="Portugal"))


async def run(cmd_type, command, arguments, services):
    return await handle_travel(cmd_type, command, arguments, services)


class TestTrips:
    async def test_list_defaults_to_current_and_summarises(self, services):
        services.trips.get_trips.return_value = [_trip()]
        result = await run("travel_trip", "list", {}, services)
        assert services.trips.get_trips.await_args.args[0].status == "current"
        assert result["trips"][0] == {
            "id": 1, "name": "Example trip", "start_date": "2031-12-17", "end_date": "2031-12-24",
            "status": "upcoming", "travelers": None, "tags": ["Family"], "photo_album_url": None,
        }

    async def test_list_passes_filters(self, services):
        services.trips.get_trips.return_value = []
        await run("travel_trip", "list", {"status": "past", "tag": "Family, Work", "q": "ex", "limit": "5"}, services)
        f = services.trips.get_trips.await_args.args[0]
        assert (f.status, f.tag, f.q, f.limit) == ("past", ["Family", "Work"], "ex", 5)

    async def test_list_rejects_an_unknown_status(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "list", {"status": "sometime"}, services)
        assert exc.value.status_code == 400 and "status must be one of" in exc.value.detail

    async def test_add_builds_the_trip(self, services):
        services.trips.create_trip.return_value = _trip()
        result = await run("travel_trip", "add", {
            "name": "Example trip", "start": "2031-12-17", "end": "2031-12-24", "tags": "Family, Work", "finance_tags": "Travel, Hotel",
        }, services)
        data: TripCreate = services.trips.create_trip.await_args.args[0]
        assert (data.start_date, data.end_date, data.tags, data.default_tag_names) == (
            date(2031, 12, 17), date(2031, 12, 24), ["family", "work"], "Travel, Hotel",
        )
        assert result["id"] == 1

    async def test_add_with_a_bad_date_is_a_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "add", {"name": "X", "start": "17/12/2031", "end": "2031-12-24"}, services)
        assert exc.value.status_code == 400 and "start must be a date" in exc.value.detail

    async def test_add_without_dates_is_a_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "add", {"name": "X"}, services)
        assert exc.value.status_code == 400

    async def test_update_only_sends_what_was_given_and_empty_clears(self, services):
        services.trips.update_trip.return_value = _trip()
        await run("travel_trip", "update", {"id": "1", "notes": "", "tags": "A"}, services)
        update = services.trips.update_trip.await_args.args[1]
        assert update.model_dump(exclude_unset=True) == {"notes": None, "tags": ["a"]}

    async def test_album_is_set_on_add_and_an_empty_album_clears_it(self, services):
        services.trips.create_trip.return_value = _trip()
        await run("travel_trip", "add", {
            "name": "X", "start": "2031-12-17", "end": "2031-12-24", "album": "https://photos.app.goo.gl/abc",
        }, services)
        assert services.trips.create_trip.await_args.args[0].photo_album_url == "https://photos.app.goo.gl/abc"
        services.trips.update_trip.return_value = _trip()
        await run("travel_trip", "update", {"id": "1", "album": ""}, services)
        assert services.trips.update_trip.await_args.args[1].model_dump(exclude_unset=True) == {"photo_album_url": None}

    async def test_an_album_that_is_not_http_is_a_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "update", {"id": "1", "album": "photos.app.goo.gl/abc"}, services)
        assert exc.value.status_code == 400 and "http" in exc.value.detail

    async def test_update_nothing_is_a_400(self, services):
        with pytest.raises(HTTPException):
            await run("travel_trip", "update", {"id": "1"}, services)

    async def test_update_unknown_trip_is_a_404(self, services):
        services.trips.update_trip.return_value = None
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "update", {"id": "9", "name": "x"}, services)
        assert exc.value.status_code == 404

    async def test_service_value_errors_become_400(self, services):
        services.trips.update_trip.side_effect = ValueError("end_date cannot be before start_date")
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "update", {"id": "1", "end": "2031-01-01"}, services)
        assert exc.value.status_code == 400 and "end_date" in exc.value.detail

    async def test_get_by_id_summarises_everything(self, services):
        services.trips.get_trip.return_value = _trip()
        services.trips.get_trip_detail.return_value = TripDetail(
            **_trip().model_dump(exclude={"status"}), legs=[_leg()], stays=[_stay()], timeline=[], warnings=[],
            visits=[_visit()], hidden_visit_count=2, leave_home_at=datetime(2031, 12, 17, 3, tzinfo=timezone.utc),
        )
        services.links.get_trip_costs.return_value = TripCosts(
            total=Cost(total_eur="25.50", transaction_count=2), by_kind=[], legs=[], stays=[], visits=[]
        )
        result = await run("travel_trip", "get", {"trip": "1"}, services)
        assert result["legs"][0]["departs"] == "2031-12-17T06:00" and result["legs"][0]["arrives"] == "2031-12-17T10:00"
        assert result["stays"][0]["place"] == "Hotel Example" and result["visits"][0]["time"] == "10:00"
        assert result["hidden_visits"] == 2 and result["leave_home_at"].startswith("2031-12-17T03:00")
        assert result["cost"]["total_eur"] == "25.50"
        assert services.trips.get_trip_detail.await_args.kwargs == {"include_all_visits": False}

    async def test_get_by_name_prefers_current_trips_then_past(self, services):
        services.trips.get_trips.side_effect = [[], [_trip(name="Old trip")]]
        services.trips.get_trip_detail.return_value = TripDetail(
            **_trip(name="Old trip").model_dump(exclude={"status"}), legs=[], stays=[], timeline=[], warnings=[]
        )
        services.links.get_trip_costs.return_value = None
        result = await run("travel_trip", "get", {"trip": "old"}, services)
        assert result["name"] == "Old trip"
        scopes = [c.args[0].status for c in services.trips.get_trips.await_args_list]
        assert scopes == ["current", "past"]

    async def test_get_next_means_the_soonest_current_trip(self, services):
        services.trips.get_trips.return_value = [_trip()]
        services.trips.get_trip_detail.return_value = TripDetail(
            **_trip().model_dump(exclude={"status"}), legs=[], stays=[], timeline=[], warnings=[]
        )
        services.links.get_trip_costs.return_value = None
        result = await run("travel_trip", "get", {"trip": "next"}, services)
        f = services.trips.get_trips.await_args.args[0]
        assert (f.status, f.q, f.limit) == ("current", None, 1) and result["cost"] is None

    async def test_get_unknown_name_is_a_404(self, services):
        services.trips.get_trips.return_value = []
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "get", {"trip": "atlantis"}, services)
        assert exc.value.status_code == 404

    async def test_delete_costs_and_apply_tags(self, services):
        services.trips.delete_trip.return_value = True
        assert "deleted" in (await run("travel_trip", "delete", {"id": "1"}, services))["message"]
        services.links.get_trip_costs.return_value = None
        with pytest.raises(HTTPException):
            await run("travel_trip", "costs", {"id": "1"}, services)
        services.default_tags.apply.return_value = ApplyTripTagsResult(tags=["travel"], added=3, tagged=2)
        result = await run("travel_trip", "apply_tags", {"id": "1", "ids": "5, #6", "before": "1"}, services)
        assert (result["added"], result["tagged"]) == (3, 2)
        services.default_tags.apply.assert_awaited_with(
            1, [ApplyTripTagsItem(transaction_id=5), ApplyTripTagsItem(transaction_id=6)], 1, 0,
        )

    async def test_apply_tags_needs_ids_and_reports_bad_ones(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "apply_tags", {"id": "1"}, services)
        assert exc.value.status_code == 400
        services.default_tags.apply.side_effect = ValueError("Not an expense in the listed dates: 9")
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "apply_tags", {"id": "1", "ids": "9"}, services)
        assert exc.value.status_code == 400
        services.default_tags.apply.side_effect = TravelNotFoundError("Trip 1 not found")
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "apply_tags", {"id": "1", "ids": "9"}, services)
        assert exc.value.status_code == 404


class TestRecapAndFilters:
    async def test_recap_by_name_returns_the_recap(self, services):
        from app.features.travel.recap.schemas import TripRecap

        services.trips.get_trips.return_value = [_trip()]
        services.recap.get_recap.return_value = TripRecap(
            trip_id=1, name="Example trip", start_date=date(2031, 12, 17), end_date=date(2031, 12, 24), status="past", days=8,
            leg_count=2, stay_count=1, visits_visited=3, visits_missed=1, visits_planned=0, cities=["Lisbon"], countries=[],
            spend=Cost(total_eur="250.00", transaction_count=3), spend_by_kind=[],
            spend_tagged=Cost(total_eur="40.00", transaction_count=1), spend_overall=Cost(total_eur="290.00", transaction_count=4), to_complete=[], highlights=[],
        )
        result = await run("travel_trip", "recap", {"trip": "example"}, services)
        assert result["days"] == 8 and result["spend"]["total_eur"] == "250.00"
        assert result["spend_tagged"]["total_eur"] == "40.00" and result["spend_overall"]["total_eur"] == "290.00"
        services.recap.get_recap.assert_awaited_once_with(1)

    async def test_insights_pass_the_filters_and_return_years_and_totals(self, services):
        from app.features.travel.insights.schemas import InsightsFigures, TravelInsights, YearInsights

        services.insights.get_insights.return_value = TravelInsights(
            include_upcoming=True, tags=["family"], years=[YearInsights(year=2025, trips=2)], totals=InsightsFigures(trips=2),
        )
        result = await run("travel_trip", "insights", {"include_upcoming": "true", "tag": "Family, Beach"}, services)
        services.insights.get_insights.assert_awaited_once_with(include_upcoming=True, tags=["Family", "Beach"])
        assert result["years"][0]["year"] == 2025 and result["totals"]["trips"] == 2

    async def test_insights_default_to_started_trips_and_no_tags(self, services):
        from app.features.travel.insights.schemas import InsightsFigures, TravelInsights

        services.insights.get_insights.return_value = TravelInsights(
            include_upcoming=False, tags=[], years=[], totals=InsightsFigures())
        await run("travel_trip", "insights", {}, services)
        services.insights.get_insights.assert_awaited_once_with(include_upcoming=False, tags=None)

    async def test_recap_needs_a_trip(self, services):
        with pytest.raises(HTTPException):
            await run("travel_trip", "recap", {}, services)

    async def test_forecast_by_id_returns_the_trip_forecast(self, services):
        services.trips.get_trip.return_value = _trip()
        services.forecast.get_forecast.return_value = TripForecast(
            trip_id=1, mode="climate", available=True, cities=[CityForecast(city="Lisbon", days=[ForecastDay(
                date=date(2031, 12, 18), min_c=8, max_c=15, precip_mm=2.5, rain=True)])],
        )
        result = await run("travel_trip", "forecast", {"trip": "1"}, services)
        assert result["mode"] == "climate"
        day = result["cities"][0]["days"][0]
        assert {k: day[k] for k in ("date", "min_c", "max_c", "precip_mm", "rain", "status")} == {
            "date": "2031-12-18", "min_c": 8.0, "max_c": 15.0, "precip_mm": 2.5, "rain": True, "status": "ok",
        }
        assert {"label", "windy", "precip_prob_max", "part_labels", "sunrise"} <= set(day)
        services.forecast.get_forecast.assert_awaited_once_with(1)

    async def test_forecast_by_name(self, services):
        services.trips.get_trips.return_value = [_trip()]
        services.forecast.get_forecast.return_value = TripForecast(trip_id=1, mode="none", available=False)
        result = await run("travel_trip", "forecast", {"trip": "example"}, services)
        assert result["available"] is False
        services.forecast.get_forecast.assert_awaited_once_with(1)

    async def test_forecast_of_an_unknown_trip(self, services):
        services.trips.get_trips.return_value = []
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "forecast", {"trip": "atlantis"}, services)
        assert exc.value.status_code == 404
        services.forecast.get_forecast.assert_not_awaited()

    async def test_forecast_of_a_trip_that_is_gone(self, services):
        services.trips.get_trips.return_value = [_trip()]
        services.forecast.get_forecast.return_value = None
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "forecast", {"trip": "example"}, services)
        assert exc.value.status_code == 404

    async def test_forecast_needs_a_trip(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "forecast", {}, services)
        assert exc.value.status_code == 400

    async def test_trip_list_filters_by_city_and_country(self, services):
        services.trips.get_trips.return_value = []
        await run("travel_trip", "list", {"city": "Lisbon", "country": "Portugal"}, services)
        f = services.trips.get_trips.await_args.args[0]
        assert (f.city, f.country) == ("Lisbon", "Portugal")


class TestLegs:
    ARGS = {
        "trip_id": "1", "mode": "flight", "origin": "Alpha", "destination": "Beta", "departs": "2031-12-17T06:30",
        "arrives": "2031-12-17T10:00", "departs_tz": "UTC", "arrives_tz": "Europe/Stockholm", "carrier": "XX", "number": "12",
    }

    async def test_add(self, services):
        services.legs.create_leg.return_value = _leg()
        await run("travel_leg", "add", self.ARGS, services)
        data: LegCreate = services.legs.create_leg.await_args.args[0]
        assert data.trip_id == 1 and data.arrives_at == datetime(2031, 12, 17, 9, tzinfo=timezone.utc)

    async def test_add_without_zones_is_a_400_naming_them(self, services):
        args = {k: v for k, v in self.ARGS.items() if k not in ("departs_tz", "arrives_tz")}
        with pytest.raises(HTTPException) as exc:
            await run("travel_leg", "add", args, services)
        assert exc.value.status_code == 400 and "departs_tz" in exc.value.detail

    async def test_add_conflict_is_a_409(self, services):
        services.legs.create_leg.side_effect = TravelConflictError("already imported")
        with pytest.raises(HTTPException) as exc:
            await run("travel_leg", "add", self.ARGS, services)
        assert exc.value.status_code == 409

    async def test_update_maps_times_and_clears_empties(self, services):
        services.legs.update_leg.return_value = _leg()
        await run("travel_leg", "update", {"id": "1", "arrives": "2031-12-17T11:00", "seat": ""}, services)
        update: LegUpdate = services.legs.update_leg.await_args.args[1]
        assert update.model_dump(exclude_unset=True) == {"arrives_at": datetime(2031, 12, 17, 11), "seat": None}

    async def test_delete_unknown(self, services):
        services.legs.delete_leg.return_value = False
        with pytest.raises(HTTPException) as exc:
            await run("travel_leg", "delete", {"id": "1"}, services)
        assert exc.value.status_code == 404


class TestStays:
    async def test_add_with_a_new_hotel_creates_the_place_first(self, services):
        services.places.create_place.return_value = _place()
        services.stays.create_stay.return_value = _stay()
        await run("travel_stay", "add", {
            "trip_id": "1", "hotel": "Hotel Example", "city": "Lisbon", "country": "Portugal", "check_in": "2031-12-18T15:00",
            "check_out": "2031-12-20T11:00", "tz": "Europe/Lisbon",
        }, services)
        place: TravelPlaceCreate = services.places.create_place.await_args.args[0]
        assert (place.kind, place.name, place.city, place.country) == ("hotel", "Hotel Example", "Lisbon", "Portugal")
        data: StayCreate = services.stays.create_stay.await_args.args[0]
        assert data.place_id == 3 and data.trip_id == 1

    async def test_add_reuses_a_hotel_with_the_same_name_in_that_city(self, services):
        services.cities.get_cities.return_value = [_LISBON]
        services.base_places.find.return_value = SimpleNamespace(id=3)
        services.places.get_place.return_value = _place()
        services.stays.create_stay.return_value = _stay()
        await run("travel_stay", "add", {
            "trip_id": "1", "hotel": "hotel example", "city": "Lisbon", "country": "Portugal", "check_in": "2031-12-18T15:00",
            "check_out": "2031-12-20T11:00", "tz": "UTC",
        }, services)
        services.places.create_place.assert_not_awaited()
        services.base_places.find.assert_awaited_once_with("hotel example", 2)
        assert services.stays.create_stay.await_args.args[0].place_id == 3

    async def test_add_with_a_place_id_never_creates(self, services):
        services.places.get_place.return_value = _place()
        services.stays.create_stay.return_value = _stay()
        await run("travel_stay", "add", {
            "trip_id": "1", "place": "3", "check_in": "2031-12-18T15:00", "check_out": "2031-12-20T11:00", "tz": "UTC",
        }, services)
        services.places.create_place.assert_not_awaited()

    async def test_unknown_place_id_is_a_404(self, services):
        services.places.get_place.return_value = None
        with pytest.raises(HTTPException) as exc:
            await run("travel_stay", "add", {"trip_id": "1", "place": "9", "check_in": "2031-12-18T15:00",
                                              "check_out": "2031-12-20T11:00", "tz": "UTC"}, services)
        assert exc.value.status_code == 404

    async def test_update_grade(self, services):
        services.stays.update_stay.return_value = _stay()
        await run("travel_stay", "update", {"id": "7", "grade": "4"}, services)
        assert services.stays.update_stay.await_args.args[1].grade == 4

    async def test_bad_grade_is_a_400(self, services):
        with pytest.raises(HTTPException):
            await run("travel_stay", "update", {"id": "7", "grade": "great"}, services)


class TestVisits:
    async def test_add_by_name_creates_the_place_with_the_given_kind(self, services):
        services.places.create_place.return_value = _place(id=5, name="Museum Example", kind="museum")
        services.visits.create_visit.return_value = _visit()
        await run("travel_visit", "add", {
            "place": "Museum Example", "kind": "museum", "city": "Lisbon", "country": "Portugal", "trip": "1", "date": "2031-12-18", "time": "10:00",
        }, services)
        place: TravelPlaceCreate = services.places.create_place.await_args.args[0]
        assert (place.kind, place.city, place.country) == ("museum", "Lisbon", "Portugal")
        visit = services.visits.create_visit.await_args.args[0]
        assert (visit.place_id, visit.trip_id, visit.visit_date, visit.visit_time, visit.status) == (5, 1, date(2031, 12, 18), time(10, 0), "planned")

    async def test_add_reuses_a_known_place(self, services):
        services.base_places.find.return_value = SimpleNamespace(id=5)
        services.places.get_place.return_value = _place(id=5, name="Museum Example", kind="museum")
        services.visits.create_visit.return_value = _visit()
        await run("travel_visit", "add", {"place": "museum example"}, services)
        services.places.create_place.assert_not_awaited()
        services.base_places.find.assert_awaited_once_with("museum example")
        assert services.visits.create_visit.await_args.args[0].place_id == 5

    async def test_add_by_a_new_name_without_a_city_creates_it_in_the_home_city(self, services):
        services.base_places.default_city_id.return_value = 15
        services.places.create_place.return_value = _place(id=5, name="Bistro Example", kind="restaurant")
        services.visits.create_visit.return_value = _visit()
        await run("travel_visit", "add", {"place": "Bistro Example", "kind": "restaurant"}, services)
        place: TravelPlaceCreate = services.places.create_place.await_args.args[0]
        assert (place.name, place.kind, place.city_id) == ("Bistro Example", "restaurant", 15)

    async def test_a_new_place_with_a_city_but_no_country_is_a_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_visit", "add", {"place": "Bistro Example", "city": "Atlantis"}, services)
        assert exc.value.status_code == 400 and "city and country" in exc.value.detail
        services.places.create_place.assert_not_awaited()

    async def test_a_name_in_several_cities_is_a_409(self, services):
        services.base_places.find.side_effect = LocationConflictError("Several places are called 'Cafe'")
        with pytest.raises(HTTPException) as exc:
            await run("travel_visit", "add", {"place": "Cafe"}, services)
        assert exc.value.status_code == 409

    async def test_add_graded_but_planned_is_a_400(self, services):
        services.places.get_place.return_value = _place()
        with pytest.raises(HTTPException) as exc:
            await run("travel_visit", "add", {"place": "3", "grade": "4"}, services)
        assert exc.value.status_code == 400 and "visited" in exc.value.detail

    async def test_bad_time_is_a_400(self, services):
        services.places.get_place.return_value = _place()
        with pytest.raises(HTTPException) as exc:
            await run("travel_visit", "add", {"place": "3", "time": "evening"}, services)
        assert "HH:MM" in exc.value.detail

    async def test_visited_with_a_grade(self, services):
        services.visits.update_visit.return_value = _visit(status="visited", grade=5)
        result = await run("travel_visit", "visited", {"id": "11", "grade": "5", "notes": "Lovely"}, services)
        update = services.visits.update_visit.await_args.args[1]
        assert update.model_dump(exclude_unset=True) == {"status": "visited", "grade": 5, "notes": "Lovely"}
        assert "graded 5/5" in result["message"]

    async def test_missed_ignores_a_grade(self, services):
        services.visits.update_visit.return_value = _visit(status="missed")
        await run("travel_visit", "missed", {"id": "11", "grade": "3"}, services)
        assert services.visits.update_visit.await_args.args[1].model_dump(exclude_unset=True) == {"status": "missed"}

    async def test_list_resolves_the_trip_and_place(self, services):
        services.trips.get_trip.return_value = _trip()
        services.places.get_place.return_value = _place()
        services.visits.get_visits.return_value = [_visit()]
        result = await run("travel_visit", "list", {"trip": "1", "place": "3", "status": "planned", "no_trip": "false"}, services)
        f = services.visits.get_visits.await_args.args[0]
        assert (f.trip_id, f.place_id, f.status, f.no_trip) == (1, 3, "planned", False)
        assert result["visits"][0]["place"] == "Museum Example"

    async def test_update_moves_a_visit_to_another_place(self, services):
        services.base_places.find.return_value = SimpleNamespace(id=8)
        services.places.get_place.return_value = _place(id=8, name="Other Museum", kind="museum")
        services.visits.update_visit.return_value = _visit()
        await run("travel_visit", "update", {"id": "11", "place": "Other Museum"}, services)
        assert services.visits.update_visit.await_args.args[1].place_id == 8

    async def test_delete_unknown(self, services):
        services.visits.delete_visit.return_value = False
        with pytest.raises(HTTPException) as exc:
            await run("travel_visit", "delete", {"id": "11"}, services)
        assert exc.value.status_code == 404


class TestLinks:
    @pytest.mark.parametrize("cmd_type,kind", [("travel_leg", "legs"), ("travel_stay", "stays"), ("travel_visit", "visits")])
    async def test_link_and_unlink(self, services, cmd_type, kind):
        services.links.link.return_value = LinkedTransactions(transactions=[], cost=Cost(total_eur="10.00", transaction_count=1))
        services.links.unlink.return_value = True
        linked = await run(cmd_type, "link", {"id": "4", "transaction_id": "9"}, services)
        services.links.link.assert_awaited_once_with(kind, 4, 9)
        assert linked["cost"]["total_eur"] == "10.00"
        assert "unlinked" in (await run(cmd_type, "unlink", {"id": "4", "transaction_id": "9"}, services))["message"]

    async def test_unlink_of_something_not_linked_is_a_400(self, services):
        services.links.unlink.return_value = False
        with pytest.raises(HTTPException) as exc:
            await run("travel_leg", "unlink", {"id": "4", "transaction_id": "9"}, services)
        assert exc.value.status_code == 400

    async def test_a_transfer_is_refused_with_a_400(self, services):
        services.links.link.side_effect = TransferNotLinkableError("Transfers can't be linked to a trip")
        with pytest.raises(HTTPException) as exc:
            await run("travel_leg", "link", {"id": "4", "transaction_id": "9"}, services)
        assert exc.value.status_code == 400

    async def test_unknown_target_is_a_404(self, services):
        services.links.link.side_effect = TravelNotFoundError("Transaction 9 not found")
        with pytest.raises(HTTPException) as exc:
            await run("travel_visit", "link", {"id": "4", "transaction_id": "9"}, services)
        assert exc.value.status_code == 404


async def test_unknown_group_and_command(services):
    with pytest.raises(HTTPException):
        await run("travel_boat", "list", {}, services)
    with pytest.raises(HTTPException):
        await run("travel_trip", "teleport", {}, services)


class TestToday:
    @staticmethod
    def _today():
        from app.features.travel.trips.today import TripToday

        return TripToday(trip_id=1, trip_name="Example trip", date=date(2031, 12, 18), timezone="UTC")

    async def test_defaults_to_the_ongoing_trip(self, services):
        services.trips.get_trips.return_value = [_trip()]
        services.trips.get_today.return_value = self._today()
        result = await run("travel_trip", "today", {}, services)
        assert services.trips.get_trips.await_args.args[0].status == "ongoing"
        assert result["trip_name"] == "Example trip"

    async def test_no_ongoing_trip_is_not_found(self, services):
        services.trips.get_trips.return_value = []
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "today", {}, services)
        assert exc.value.status_code == 404

    async def test_a_named_trip_is_looked_up_by_name(self, services):
        services.trips.get_trips.return_value = [_trip()]
        services.trips.get_today.return_value = self._today()
        await run("travel_trip", "today", {"trip": "example"}, services)
        services.trips.get_today.assert_awaited_once_with(1)


class TestOtherEvents:
    @staticmethod
    def _event(event_id, title, start, recurring, all_day=False):
        from app.features.travel.other_events import OtherEvent

        return OtherEvent(
            event_id=event_id, title=title, start_datetime=start, end_datetime=start.replace(hour=start.hour + 1),
            all_day=all_day, recurring=recurring, snoozed=False,
        )

    async def test_groups_recurring_occurrences_per_event_and_lists_one_offs(self, services):
        services.trips.get_trips.return_value = [_trip()]
        services.snooze.get_other_events.return_value = [
            self._event(4, "Course", datetime(2031, 12, 18, 18), recurring=True),
            self._event(9, "Dentist", datetime(2031, 12, 19, 9), recurring=False),
            self._event(4, "Course", datetime(2031, 12, 22, 18), recurring=True),
        ]

        result = await run("travel_trip", "other_events", {"trip": "example"}, services)

        services.snooze.get_other_events.assert_awaited_once_with(1)
        assert result["recurring"] == [{"event_id": 4, "title": "Course", "time": "18:00", "dates": ["2031-12-18", "2031-12-22"]}]
        assert result["one_off"] == [{"event_id": 9, "title": "Dentist", "start": "2031-12-19T09:00:00", "all_day": False}]
        assert result["trip_id"] == 1

    async def test_all_day_recurring_events_have_no_time(self, services):
        services.trips.get_trips.return_value = [_trip()]
        services.snooze.get_other_events.return_value = [
            self._event(5, "School holiday", datetime(2031, 12, 18, 0), recurring=True, all_day=True),
        ]

        result = await run("travel_trip", "other_events", {"trip": "example"}, services)

        assert result["recurring"][0]["time"] is None

    async def test_trip_is_required(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "other_events", {}, services)
        assert exc.value.status_code == 400

    async def test_unavailable_without_the_snooze_service(self, services):
        from dataclasses import replace

        services.trips.get_trips.return_value = [_trip()]
        with pytest.raises(HTTPException) as exc:
            await run("travel_trip", "other_events", {"trip": "example"}, replace(services, snooze=None))
        assert exc.value.status_code == 400


class TestNote:
    @pytest.fixture
    def noted(self, services):
        from app.features.travel.trips.today import TripToday

        services.trips.get_trips.return_value = [_trip()]
        services.trips.get_today.return_value = TripToday(trip_id=1, trip_name="Example trip", date=date(2031, 12, 18), timezone="UTC")
        services.trips.get_trip_detail.return_value = TripDetail(
            **_trip().model_dump(exclude={"status"}), legs=[], stays=[], timeline=[], warnings=[], visits=[_visit()],
        )
        return services

    async def test_appends_a_stamped_note_to_the_started_visit(self, noted):
        from freezegun import freeze_time

        with freeze_time("2031-12-18 12:00:00"):
            result = await run("travel_visit", "note", {"text": "lovely"}, noted)
        update = noted.visits.update_visit.await_args
        assert update.args[0] == 11 and update.args[1].notes == "[2031-12-18 12:00] lovely"
        assert "Museum Example" in result["message"]

    async def test_writes_nothing_when_no_visit_has_started(self, noted):
        from freezegun import freeze_time

        with freeze_time("2031-12-18 08:00:00"):
            result = await run("travel_visit", "note", {"text": "early"}, noted)
        noted.visits.update_visit.assert_not_awaited()
        assert "not saved" in result["message"]

    async def test_needs_text_and_an_ongoing_trip(self, noted):
        with pytest.raises(HTTPException):
            await run("travel_visit", "note", {}, noted)
        noted.trips.get_trips.return_value = []
        with pytest.raises(HTTPException) as exc:
            await run("travel_visit", "note", {"text": "x"}, noted)
        assert exc.value.status_code == 404


def _traveler(id=1, label="child", age=None, birth_year=None, needs=()):
    return TravelerRead(
        id=id, trip_id=1, label=label, age=age, birth_year=birth_year, age_on_trip=age, needs=list(needs),
        created_at=NOW, updated_at=NOW,
    )


class TestTravelers:
    async def test_add_finds_the_trip_and_parses_the_needs(self, services):
        services.trips.get_trip.return_value = _trip()
        services.travelers.create_traveler.return_value = _traveler()
        result = await run("travel_traveler", "add", {
            "trip": "1", "label": "grandmother Ana", "birth_year": "1950", "needs": "no_stairs, Wheelchair",
        }, services)
        data: TravelerCreate = services.travelers.create_traveler.await_args.args[0]
        assert (data.trip_id, data.label, data.birth_year, data.age) == (1, "grandmother Ana", 1950, None)
        assert data.needs == ["wheelchair", "no_stairs"]
        assert result["id"] == 1

    async def test_add_with_age_and_birth_year_is_a_400(self, services):
        services.trips.get_trip.return_value = _trip()
        with pytest.raises(HTTPException) as exc:
            await run("travel_traveler", "add", {"trip": "1", "label": "child", "age": "5", "birth_year": "2020"}, services)
        assert exc.value.status_code == 400

    async def test_add_with_an_unknown_need_is_a_400(self, services):
        services.trips.get_trip.return_value = _trip()
        with pytest.raises(HTTPException) as exc:
            await run("travel_traveler", "add", {"trip": "1", "label": "child", "needs": "jetpack"}, services)
        assert exc.value.status_code == 400

    async def test_add_with_a_bad_age_is_a_400(self, services):
        services.trips.get_trip.return_value = _trip()
        with pytest.raises(HTTPException) as exc:
            await run("travel_traveler", "add", {"trip": "1", "label": "child", "age": "five"}, services)
        assert exc.value.status_code == 400 and "age" in exc.value.detail

    async def test_add_without_a_trip_is_a_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_traveler", "add", {"label": "child"}, services)
        assert exc.value.status_code == 400

    async def test_list(self, services):
        services.trips.get_trip.return_value = _trip()
        services.travelers.get_travelers.return_value = [_traveler(age=4, needs=["stroller"])]
        result = await run("travel_traveler", "list", {"trip": "1"}, services)
        assert result == {"trip_id": 1, "count": 1, "travelers": [{
            "id": 1, "label": "child", "age_on_trip": 4, "age": 4, "birth_year": None, "needs": ["stroller"],
        }]}

    async def test_update_clears_with_empty_values(self, services):
        services.travelers.update_traveler.return_value = _traveler()
        await run("travel_traveler", "update", {"id": "1", "age": "", "needs": ""}, services)
        data: TravelerUpdate = services.travelers.update_traveler.await_args.args[1]
        assert data.model_dump(exclude_unset=True) == {"age": None, "needs": []}

    async def test_update_without_fields_is_a_400(self, services):
        with pytest.raises(HTTPException) as exc:
            await run("travel_traveler", "update", {"id": "1"}, services)
        assert exc.value.status_code == 400

    async def test_update_unknown_is_a_404(self, services):
        services.travelers.update_traveler.return_value = None
        with pytest.raises(HTTPException) as exc:
            await run("travel_traveler", "update", {"id": "9", "label": "x"}, services)
        assert exc.value.status_code == 404

    async def test_delete(self, services):
        services.travelers.delete_traveler.return_value = True
        assert (await run("travel_traveler", "delete", {"id": "1"}, services))["message"] == "Traveller 1 deleted"
        services.travelers.delete_traveler.return_value = False
        with pytest.raises(HTTPException) as exc:
            await run("travel_traveler", "delete", {"id": "1"}, services)
        assert exc.value.status_code == 404

    async def test_trip_get_lists_the_people(self, services):
        services.trips.get_trip.return_value = _trip()
        services.trips.get_trip_detail.return_value = TripDetail(
            **_trip().model_dump(exclude={"status"}), legs=[], stays=[], timeline=[], warnings=[],
            people=[_traveler(age=4)],
        )
        services.links.get_trip_costs.return_value = None
        result = await run("travel_trip", "get", {"trip": "1"}, services)
        assert result["people"][0]["label"] == "child"


class TestIdeaResultsAreJson:
    """The command result is stored in a JSON column: a Decimal or a date in it is a 500."""

    def _idea(self):
        price = PriceRead(
            id=4, idea_id=1, observed_on=date(2031, 1, 2), depart_date=None, return_date=None, city_id=None,
            flights_eur=Decimal("80"), stay_eur=None, other_eur=None, total_eur=Decimal("80.00"), source="web", url=None,
            note=None, created_at=NOW,
        )
        return IdeaRead(
            id=1, title="Example idea", status="idea", dropped_reason=None, region=None, cities=[], window_start=date(2031, 3, 1),
            window_end=date(2031, 3, 9), nights_min=None, nights_max=None, season=None, year=None, strategy="plan",
            target_price_eur=Decimal("100.00"), target_discount_pct=None, travelers=None, budget_eur=Decimal("200.00"),
            estimated_cost_eur=Decimal("150.00"), estimate_breakdown=None, estimated_on=date(2031, 1, 1), notes=None,
            source="advisor", trip_id=None, tags=[], airports=None, max_flight_hours=None, direct_only=None, likes=None,
            dislikes=None, profile_notes=None, created_at=NOW, updated_at=NOW,
            figures=PriceFigures(count=1, latest=price, target_met=True),
        )

    async def test_list(self, services):
        services.ideas.get_ideas.return_value = [self._idea()]
        result = await run("travel_idea", "list", {"status": "all"}, services)
        summary = json.loads(json.dumps(result))["ideas"][0]
        assert (summary["budget_eur"], summary["latest_price_eur"], summary["estimated_on"]) == ("200.00", "80.00", "2031-01-01")

    async def test_price(self, services):
        services.ideas.add_price.return_value = self._idea().figures.latest
        result = await run("travel_idea", "price", {"id": "1", "flights": "80"}, services)
        assert json.loads(json.dumps(result))["total_eur"] == "80.00"
