from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.features.briefing.schemas import HolidayItem
from app.features.travel.profile import free_time
from app.features.travel.profile.schemas import FreeEvent, PtoNeed, TravelProfileRead
from app.features.travel.profile.service import TravelProfileService, parse_people
from app.features.travel.settings_schemas import TravelSettingsRead

AUTH = {"Authorization": "Bearer test-api-token"}
TODAY = date(2026, 12, 15)


class TestFreeTime:
    def test_season_of_a_date(self):
        assert [free_time.season_of(date(2026, m, 1)) for m in (1, 4, 7, 10, 12)] == ["winter", "spring", "summer", "autumn", "winter"]

    def test_a_friday_or_monday_holiday_gives_a_long_weekend(self):
        spans = free_time.long_weekends({date(2027, 4, 2), date(2027, 5, 3)})  # Friday, Monday
        assert spans == [(date(2027, 4, 2), date(2027, 4, 4), "long weekend"), (date(2027, 5, 1), date(2027, 5, 3), "long weekend")]

    def test_a_thursday_holiday_is_a_bridge_over_the_friday(self):
        assert free_time.long_weekends({date(2027, 6, 10)}) == [(date(2027, 6, 10), date(2027, 6, 13), "bridge")]

    def test_a_tuesday_holiday_is_a_bridge_over_the_monday(self):
        assert free_time.long_weekends({date(2027, 6, 8)}) == [(date(2027, 6, 5), date(2027, 6, 8), "bridge")]

    def test_a_midweek_holiday_next_to_another_holiday_is_no_bridge(self):
        assert free_time.long_weekends({date(2027, 6, 10), date(2027, 6, 11)}) == [(date(2027, 6, 11), date(2027, 6, 13), "long weekend")]

    def test_touching_and_overlapping_ranges_merge_and_list_their_kinds(self):
        windows = free_time.merge_windows([
            (date(2027, 4, 1), date(2027, 4, 5), "school holidays"),
            (date(2027, 4, 5), date(2027, 4, 9), "pto"),
            (date(2027, 4, 10), date(2027, 4, 11), "long weekend"),
            (date(2027, 6, 1), date(2027, 6, 2), "pto"),
        ])
        assert [(w.start, w.end, w.kinds) for w in windows] == [
            (date(2027, 4, 1), date(2027, 4, 11), ["school holidays", "pto", "long weekend"]),
            (date(2027, 6, 1), date(2027, 6, 2), ["pto"]),
        ]

    def test_days_off_needed_skip_weekends_holidays_and_planned_days_off(self):
        # Mon 5 to Sun 11 April 2027: five workdays, Wednesday a holiday, Thursday already a day off.
        needed = free_time.pto_days_needed(date(2027, 4, 5), date(2027, 4, 11), {date(2027, 4, 7)}, {date(2027, 4, 8)})
        assert needed == [date(2027, 4, 5), date(2027, 4, 6), date(2027, 4, 9)]

    def test_an_all_day_event_ends_on_its_stored_last_day(self):
        assert free_time.event_span(date(2027, 4, 1), date(2027, 4, 5)) == (date(2027, 4, 1), date(2027, 4, 5))
        assert free_time.event_span(date(2027, 4, 5), date(2027, 4, 1)) == (date(2027, 4, 5), date(2027, 4, 5))


class TestParsePeople:
    def test_relation_and_birth_year_give_the_age(self):
        people = parse_people("partner 1985\nchild 2019\ngreat aunt 1950", TODAY)
        assert [(p.relation, p.birth_year, p.age) for p in people] == [("partner", 1985, 41), ("child", 2019, 7), ("great aunt", 1950, 76)]

    def test_lines_without_a_year_are_skipped(self):
        assert parse_people("child\n\nfriend nineteen\nchild 3000", TODAY) == []


def _service(**overrides) -> TravelProfileService:
    service = TravelProfileService(MagicMock(), AsyncMock())
    service._settings = AsyncMock()
    service._settings.get.return_value = TravelSettingsRead(
        airport_buffer_min=120, home_to_airport_min=45, profile_people="partner 1985\nchild 2019", profile_airports="lis, opo",
        profile_max_flight_hours_kids=4, profile_likes="beach\n\nold towns", profile_notes="passports valid",
    )
    service._tags = AsyncMock()
    service._tags.get_tag_by_name.return_value = SimpleNamespace(id=7)
    service._budgets = AsyncMock()
    service._budgets.get_open_tag.return_value = SimpleNamespace(amount=Decimal("200"))
    service._transactions = AsyncMock()
    service._transactions.get_tag_budget_spending.return_value = (Decimal("900"), 0)
    service._upcoming = AsyncMock()
    service._upcoming.upcoming.return_value = SimpleNamespace(items=[
        SimpleNamespace(kind="trip", amount=Decimal("700"), date=date(2026, 12, 17)),
        SimpleNamespace(kind="trip", amount=Decimal("500"), date=date(2027, 3, 1)),
        SimpleNamespace(kind="trip", amount=None, date=date(2026, 12, 20)),
        SimpleNamespace(kind="birthday", amount=None, date=date(2026, 12, 22)),
    ])
    service._ideas = AsyncMock()
    service._ideas.get_booked_without_trip.return_value = []
    service._insights = AsyncMock()
    service._insights.get_insights.return_value = SimpleNamespace(years=[SimpleNamespace(year=2025, trips=3, nights=14)])
    service._trips = AsyncMock()
    service._trips.get_trips_in_window.return_value = [
        SimpleNamespace(start_date=date(2025, 7, 1)), SimpleNamespace(start_date=date(2025, 8, 1)), SimpleNamespace(start_date=date(2026, 12, 1)),
    ]
    service._events = AsyncMock()
    service._events.get_distinct_tags.return_value = ["pto", "pto sam", "ptolemy", "school holidays", "work"]
    for key, value in overrides.items():
        setattr(service, key, value)
    return service


def _event(title, start, end):
    return SimpleNamespace(title=title, start_datetime=datetime.combine(start, datetime.min.time()), end_datetime=datetime.combine(end, datetime.min.time()))


class TestProfileFacts:
    @pytest.mark.asyncio
    async def test_the_profile_is_read_with_ages_airports_and_lines(self):
        service = _service()
        service._events.get_events.return_value = []
        with patch("app.features.travel.profile.service.local_today", return_value=TODAY):
            profile = await service.get()
        assert [(p.relation, p.age) for p in profile.people] == [("partner", 41), ("child", 7)]
        assert profile.airports == ["LIS", "OPO"]
        assert profile.max_flight_hours_kids == 4 and profile.max_flight_hours_adults is None
        assert profile.likes == ["beach", "old towns"] and profile.notes == "passports valid"
        assert profile.trips_per_year[0].trips == 3
        assert profile.season_split == {"summer": 2, "winter": 1}

    @pytest.mark.asyncio
    async def test_the_year_budget_is_twelve_months_minus_spend_and_committed_trips_of_the_year(self):
        service = _service()
        service._events.get_events.return_value = []
        with patch("app.features.travel.profile.service.local_today", return_value=TODAY):
            budget = (await service.get()).budget
        assert budget.budget_set and budget.year_budget_eur == Decimal("2400.00")
        assert budget.spent_this_year_eur == Decimal("900.00")
        assert budget.committed_upcoming_eur == Decimal("700.00")  # the 2027 trip and the unpriced one are not counted
        assert budget.left_eur == Decimal("800.00")

    @pytest.mark.asyncio
    async def test_without_a_travel_budget_the_skill_is_told_to_ask(self):
        service = _service()
        service._budgets.get_open_tag.return_value = None
        service._events.get_events.return_value = []
        with patch("app.features.travel.profile.service.local_today", return_value=TODAY):
            profile = await service.get()
        assert not profile.budget.budget_set and profile.budget.left_eur is None
        assert any("budget" in note for note in profile.notes_for_skill)

    @pytest.mark.asyncio
    async def test_without_the_travel_tag_there_is_no_budget_either(self):
        service = _service()
        service._tags.get_tag_by_name.return_value = None
        service._events.get_events.return_value = []
        with patch("app.features.travel.profile.service.local_today", return_value=TODAY):
            assert not (await service.get()).budget.budget_set

    @pytest.mark.asyncio
    async def test_free_windows_merge_school_breaks_days_off_and_long_weekends(self):
        service = _service()
        service._holidays.get_holidays.return_value = [HolidayItem(name="x", local_name="x", country="PT", days_until=1, date=date(2027, 4, 2))]

        async def events(filters):
            if filters.tags == ["school holidays"]:
                return [_event("Easter break", date(2027, 3, 29), date(2027, 4, 9))]
            return [_event("PTO partner", date(2027, 4, 6), date(2027, 4, 6))]
        service._events.get_events.side_effect = events
        with patch("app.features.travel.profile.service.local_today", return_value=TODAY):
            profile = await service.get()
        window = profile.free_windows[0]
        assert (window.start, window.end) == (date(2027, 3, 29), date(2027, 4, 9))
        assert window.kinds == ["school holidays", "long weekend", "pto"]
        # Ten workdays Mon 29 March to Fri 9 April: minus Good Friday (2 April) and the planned day off (6 April).
        assert window.pto_days_needed == 8
        assert profile.public_holidays_available
        # Everyone's days off count, tagged `pto` or `pto <name>`.
        asked = [c.args[0].tags for c in service._events.get_events.await_args_list]
        assert ["pto", "pto sam"] in asked

    @pytest.mark.asyncio
    async def test_the_notes_say_what_is_missing(self):
        service = _service()
        service._holidays.get_holidays.return_value = []
        service._events.get_events.return_value = []
        with patch("app.features.travel.profile.service.local_today", return_value=TODAY):
            profile = await service.get()
        assert not profile.public_holidays_available
        text = " ".join(profile.notes_for_skill)
        assert "Public holidays" in text and "school breaks" in text and "days off" in text

    @pytest.mark.asyncio
    async def test_no_holiday_provider_is_reported_the_same_way(self):
        service = _service()
        service._holidays = None
        service._events.get_events.return_value = []
        with patch("app.features.travel.profile.service.local_today", return_value=TODAY):
            assert not (await service.get()).public_holidays_available

    @pytest.mark.asyncio
    async def test_pto_needed_for_a_range(self):
        service = _service()
        service._holidays.get_holidays.return_value = [HolidayItem(name="x", local_name="x", country="PT", days_until=1, date=date(2027, 4, 7))]
        service._events.get_events.return_value = [_event("PTO partner", date(2027, 4, 8), date(2027, 4, 8))]
        with patch("app.features.travel.profile.service.local_today", return_value=TODAY):
            need = await service.pto_needed(date(2027, 4, 5), date(2027, 4, 11))
        assert need.workdays == 5 and need.pto_days_needed == 3
        assert need.public_holidays == [date(2027, 4, 7)] and need.already_off == [date(2027, 4, 8)]


@pytest.fixture
def profile_api():
    import app.dependencies as deps
    from app.main import app

    service = AsyncMock()
    app.dependency_overrides[deps.get_travel_profile_service] = lambda: service
    yield TestClient(app), service
    app.dependency_overrides.clear()


class TestProfileApi:
    def test_get_returns_the_profile(self, profile_api):
        client, service = profile_api
        service.get.return_value = TravelProfileRead(
            as_of=TODAY, people=[], airports=["LIS"], max_flight_hours_kids=None, max_flight_hours_adults=None, direct_only=False,
            likes=[], dislikes=[], notes="", budget={"year": 2026, "budget_set": False}, trips_per_year=[], season_split={},
            school_breaks=[FreeEvent(title="Easter", start=date(2027, 3, 29), end=date(2027, 4, 9))], days_off=[], free_windows=[],
            public_holidays_available=True,
        )
        body = client.get("/travel/profile", headers=AUTH).json()
        assert body["airports"] == ["LIS"] and body["school_breaks"][0]["title"] == "Easter"

    def test_pto_needs_a_valid_range(self, profile_api):
        client, service = profile_api
        resp = client.get("/travel/profile/pto?start=2027-04-09&end=2027-04-05", headers=AUTH)
        assert resp.status_code == 422
        service.pto_needed.assert_not_awaited()

    def test_pto_returns_the_days(self, profile_api):
        client, service = profile_api
        service.pto_needed.return_value = PtoNeed(
            start=date(2027, 4, 5), end=date(2027, 4, 9), workdays=5, public_holidays=[], already_off=[], pto_days_needed=5,
            days=[date(2027, 4, 5)], public_holidays_available=False,
        )
        assert client.get("/travel/profile/pto?start=2027-04-05&end=2027-04-09", headers=AUTH).json()["pto_days_needed"] == 5

    def test_requires_auth(self, profile_api):
        client, _ = profile_api
        assert client.get("/travel/profile").status_code == 403


class TestProfileCommand:
    @pytest.fixture
    def services(self):
        from app.assistant.commands.handlers.travel import TravelServices

        return TravelServices(
            trips=AsyncMock(), legs=AsyncMock(), stays=AsyncMock(), travelers=AsyncMock(), places=AsyncMock(), visits=AsyncMock(),
            links=AsyncMock(), default_tags=AsyncMock(), recap=AsyncMock(), forecast=AsyncMock(),
            profile=AsyncMock(), settings=AsyncMock(),
        )

    async def test_get_returns_the_profile_as_json(self, services):
        from app.assistant.commands.handlers.travel import handle_travel

        services.profile.get.return_value = TravelProfileRead(
            as_of=TODAY, people=[], airports=[], max_flight_hours_kids=None, max_flight_hours_adults=None, direct_only=False,
            likes=[], dislikes=[], notes="", budget={"year": 2026, "budget_set": False}, trips_per_year=[], season_split={},
            school_breaks=[], days_off=[], free_windows=[], public_holidays_available=True,
        )
        result = await handle_travel("travel_profile", "get", {}, services)
        assert result["as_of"] == "2026-12-15" and result["budget"]["budget_set"] is False

    async def test_set_writes_the_given_fields_to_the_settings(self, services):
        from app.assistant.commands.handlers.travel import handle_travel

        services.profile.get.return_value = TravelProfileRead(
            as_of=TODAY, people=[], airports=[], max_flight_hours_kids=None, max_flight_hours_adults=None, direct_only=False,
            likes=[], dislikes=[], notes="", budget={"year": 2026, "budget_set": False}, trips_per_year=[], season_split={},
            school_breaks=[], days_off=[], free_windows=[], public_holidays_available=True,
        )
        await handle_travel("travel_profile", "set", {
            "people": "partner 1985\\nchild 2019", "max_hours_kids": "4", "direct_only": "true", "likes": "",
        }, services)
        update = services.settings.update.await_args.args[0]
        assert update.model_dump(exclude_unset=True) == {
            "profile_people": "partner 1985\nchild 2019", "profile_max_flight_hours_kids": 4,
            "profile_direct_only": True, "profile_likes": "",
        }

    async def test_set_with_nothing_is_a_400(self, services):
        from fastapi import HTTPException

        from app.assistant.commands.handlers.travel import handle_travel

        with pytest.raises(HTTPException) as err:
            await handle_travel("travel_profile", "set", {}, services)
        assert err.value.status_code == 400

    async def test_pto_needs_both_dates_in_order(self, services):
        from fastapi import HTTPException

        from app.assistant.commands.handlers.travel import handle_travel

        with pytest.raises(HTTPException):
            await handle_travel("travel_profile", "pto", {"start": "2027-04-05"}, services)
        with pytest.raises(HTTPException):
            await handle_travel("travel_profile", "pto", {"start": "2027-04-09", "end": "2027-04-05"}, services)
        services.profile.pto_needed.return_value = PtoNeed(
            start=date(2027, 4, 5), end=date(2027, 4, 9), workdays=5, public_holidays=[], already_off=[], pto_days_needed=5,
            days=[], public_holidays_available=True,
        )
        result = await handle_travel("travel_profile", "pto", {"start": "2027-04-05", "end": "2027-04-09"}, services)
        assert result["pto_days_needed"] == 5
