from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.features.finance.upcoming.service import UpcomingService, _next_birthday

D = Decimal
TODAY = date(2026, 12, 14)


def _trip(id, name, start, end):
    trip = MagicMock(start_date=start, end_date=end)
    trip.id, trip.name = id, name
    return trip


def _spend(total):
    return MagicMock(overall=MagicMock(total_eur=D(total)))


def _contact(name, birthday, is_self=False):
    contact = MagicMock(birthday=birthday, is_self=is_self)
    contact.name = name
    return contact


@pytest.fixture
def service():
    svc = UpcomingService.__new__(UpcomingService)
    svc._trips = AsyncMock()
    svc._spends = AsyncMock()
    svc._contacts = AsyncMock()
    svc._trips.get_trips_in_window.return_value = []
    svc._contacts.get_all_with_birthday.return_value = []
    return svc


@pytest.fixture(autouse=True)
def _today():
    with patch("app.features.finance.upcoming.service.local_today", return_value=TODAY):
        yield


class TestTrips:
    async def test_a_trip_is_priced_from_the_daily_cost_of_past_trips_minus_what_is_charged(self, service):
        upcoming = [_trip(1, "Next", date(2027, 2, 1), date(2027, 2, 10))]  # 10 days
        past = [_trip(2, "Old", date(2026, 5, 1), date(2026, 5, 5))]  # 5 days, 1000 -> 200 a day
        service._trips.get_trips_in_window.side_effect = [upcoming, past]
        service._spends.get_trip_spends.return_value = {1: _spend("300"), 2: _spend("1000")}

        result = await service.upcoming(6)

        item = result.items[0]
        assert item.kind == "trip" and item.date == date(2027, 2, 1)
        assert item.amount == D("1700.00") and item.already_charged == D("300.00")
        assert result.priced_total == D("1700.00")
        assert [(m.period, m.total) for m in result.monthly_totals] == [("2027-02", D("1700.00"))]
        assert any("rough" in n for n in result.notes)

    async def test_the_estimate_never_goes_below_what_is_already_charged(self, service):
        upcoming = [_trip(1, "Next", date(2027, 1, 5), date(2027, 1, 6))]
        past = [_trip(2, "Old", date(2026, 5, 1), date(2026, 5, 10))]
        service._trips.get_trips_in_window.side_effect = [upcoming, past]
        service._spends.get_trip_spends.return_value = {1: _spend("900"), 2: _spend("1000")}

        assert (await service.upcoming(6)).items[0].amount == D("0.00")

    async def test_without_past_trip_spend_the_trip_is_unpriced(self, service):
        upcoming = [_trip(1, "Next", date(2027, 2, 1), date(2027, 2, 3))]
        service._trips.get_trips_in_window.side_effect = [upcoming, []]
        service._spends.get_trip_spends.return_value = {1: _spend("0")}

        result = await service.upcoming(6)

        assert result.items[0].amount is None and result.priced_total == D("0.00") and result.unpriced_count == 1
        assert any("not priced" in n for n in result.notes)

    async def test_a_trip_already_underway_is_not_an_upcoming_trip(self, service):
        service._trips.get_trips_in_window.side_effect = [[_trip(1, "Now", date(2026, 12, 10), date(2026, 12, 20))], []]

        assert (await service.upcoming(6)).items == []


class TestBirthdays:
    async def test_birthdays_in_the_window_are_listed_without_an_amount(self, service):
        service._contacts.get_all_with_birthday.return_value = [
            _contact("Ana", date(1990, 12, 20)), _contact("Far", date(1990, 11, 1)), _contact("Me", date(1990, 12, 25), is_self=True),
        ]

        result = await service.upcoming(3)

        assert [(i.label, i.date, i.amount) for i in result.items] == [("Ana", date(2026, 12, 20), None)]
        assert result.unpriced_count == 1 and result.priced_total == D("0.00")

    @pytest.mark.parametrize("birthday,expected", [
        (date(1990, 12, 14), date(2026, 12, 14)),
        (date(1990, 12, 13), date(2027, 12, 13)),
        (date(2000, 2, 29), date(2027, 3, 1)),
    ])
    def test_next_birthday(self, birthday, expected):
        assert _next_birthday(birthday, TODAY) == expected
