from datetime import date, datetime, time, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from freezegun import freeze_time

from travel_city_helpers import city_ref
from app.features.travel.settings_schemas import TravelSettingsRead
from app.features.travel.trips import forecast as fc
from app.features.travel.trips.forecast import (
    WeatherLimits, a_year_earlier, day_part_probabilities, label_day, pick_mode, probability_label, rows_from_daily,
)
from app.features.travel.trips.forecast_service import TripForecastService

TODAY = date(2026, 12, 10)


class TestPickMode:
    def test_forecast_within_two_weeks_of_the_start(self):
        assert pick_mode(date(2026, 12, 20), TODAY) == "forecast"

    def test_ongoing_trip_uses_the_forecast(self):
        assert pick_mode(date(2026, 12, 5), TODAY) == "forecast"

    def test_far_trip_uses_last_years_climate(self):
        assert pick_mode(date(2027, 3, 1), TODAY) == "climate"


def test_a_year_earlier_handles_leap_day():
    assert a_year_earlier(date(2028, 2, 29)) == date(2027, 2, 28)
    assert a_year_earlier(date(2027, 3, 1)) == date(2026, 3, 1)


class TestRowsFromDaily:
    def test_rows_take_the_trips_dates_and_every_column(self):
        daily = {
            "time": ["2026-12-14", "2026-12-15"],
            "temperature_2m_min": [1.0, 2.0], "temperature_2m_max": [5.0, 6.0], "precipitation_sum": [0.4, 3.0],
            "apparent_temperature_min": [-2.0, 0.0], "apparent_temperature_max": [3.0, 4.0],
            "precipitation_probability_max": [20, 80], "windspeed_10m_max": [12.0, 45.0],
            "sunrise": ["2026-12-14T07:52", "2026-12-15T07:53"], "sunset": ["2026-12-14T17:01", "2026-12-15T17:01"],
        }
        rows = rows_from_daily(daily, [date(2027, 3, 1), date(2027, 3, 2)])
        assert rows[1] == {
            "day": date(2027, 3, 2), "min_c": 2.0, "max_c": 6.0, "precip_mm": 3.0, "feels_min_c": 0.0, "feels_max_c": 4.0,
            "precip_prob_max": 80, "precip_prob_am": None, "precip_prob_pm": None, "precip_prob_eve": None,
            "wind_max_kmh": 45.0, "sunrise": time(7, 53), "sunset": time(17, 1),
        }

    def test_missing_columns_become_none(self):
        [row] = rows_from_daily({}, [date(2027, 3, 1)])
        assert row["min_c"] is None and row["precip_prob_max"] is None and row["sunrise"] is None

    def test_hourly_probabilities_fold_into_day_parts_by_the_day_answered(self):
        hourly = {"time": [f"2026-12-14T{h:02d}:00" for h in (5, 6, 11, 12, 17, 18, 22, 23)],
                  "precipitation_probability": [99, 10, 40, 5, 30, 70, 20, 99]}
        # The hours belong to 2026-12-14 (what Open-Meteo answered), shown on the trip's own date.
        [row] = rows_from_daily({"time": ["2026-12-14"], "hourly": hourly}, [date(2027, 3, 1)])
        assert (row["precip_prob_am"], row["precip_prob_pm"], row["precip_prob_eve"]) == (40, 30, 70)

    def test_hours_without_a_value_are_skipped(self):
        parts = day_part_probabilities({"time": ["2026-12-14T08:00", "2026-12-14T09:00"], "precipitation_probability": [None, 15]})
        assert parts == {date(2026, 12, 14): {"am": 15}}
        assert day_part_probabilities(None) == {}


class TestLabelDay:
    L = WeatherLimits()

    def test_a_probability_over_the_wet_limit_is_wet_and_mixed_sits_between(self):
        assert label_day(15, 15, 0, 61, 5, self.L)[0] == "wet"
        assert label_day(15, 15, 0, 60, 5, self.L)[0] == "mixed"
        assert label_day(15, 15, 0, 31, 5, self.L)[0] == "mixed"
        assert label_day(15, 15, 0, 30, 5, self.L) == ("good", "probability", False)

    def test_without_a_probability_wet_comes_from_precipitation_and_the_basis_says_so(self):
        assert label_day(15, None, 2.0, None, None, self.L) == ("wet", "precip_mm", False)
        assert label_day(15, None, 1.9, None, None, self.L) == ("good", "precip_mm", False)

    def test_hot_uses_the_high_and_cold_the_feels_like_high(self):
        assert label_day(32, 33, 0, 0, 5, self.L)[0] == "hot"
        assert label_day(31.9, 40, 0, 0, 5, self.L)[0] == "good"
        assert label_day(8, 3, 0, 0, 5, self.L)[0] == "cold"
        assert label_day(4, None, 0, 0, 5, self.L)[0] == "cold"

    def test_wet_wins_over_hot_and_wind_is_a_modifier(self):
        assert label_day(35, 35, 0, 90, 41, self.L) == ("wet", "probability", True)
        assert label_day(20, 20, 0, 0, 40, self.L)[2] is False

    def test_a_day_without_values_has_no_label(self):
        assert label_day(None, None, None, None, None, self.L) == (None, None, False)


def test_a_part_label_follows_the_same_limits():
    assert probability_label(61, WeatherLimits()) == "wet" and probability_label(0, WeatherLimits()) == "good"
    assert probability_label(None, WeatherLimits()) is None


def _stay(city="Beta", lat=None, lng=None, check_in=datetime(2026, 12, 17, 14), check_out=datetime(2026, 12, 19, 10)):
    ref = city_ref(city)
    return SimpleNamespace(place=SimpleNamespace(city_id=ref.id, city=ref, latitude=lat, longitude=lng),
                           check_in_at=check_in, check_out_at=check_out, timezone="UTC")


def _leg(origin, destination, departs_at, arrives_at):
    origin_city = city_ref(origin) if origin else None
    destination_city = city_ref(destination) if destination else None
    return SimpleNamespace(origin_city=origin_city, destination_city=destination_city,
                           origin_city_id=origin_city.id if origin_city else None,
                           destination_city_id=destination_city.id if destination_city else None,
                           origin=origin, destination=destination, departs_at=departs_at.replace(tzinfo=timezone.utc),
                           arrives_at=arrives_at.replace(tzinfo=timezone.utc), departs_tz="UTC", arrives_tz="UTC")


class FakeWeatherRepo:
    """The saved-weather table in memory: upsert replaces by (city_id, day)."""

    def __init__(self):
        self.rows: dict[tuple[str, date], SimpleNamespace] = {}

    async def get_weather(self, trip_id):
        return list(self.rows.values())

    async def upsert_weather(self, trip_id, rows):
        for row in rows:
            self.rows[row["city_id"], row["day"]] = SimpleNamespace(**row)


def _saved_row(**values):
    """A `trip_weather` row as the table holds it: every weather column null unless given."""
    columns = dict.fromkeys(("min_c", "max_c", "precip_mm", "feels_min_c", "feels_max_c", "precip_prob_max", "precip_prob_am",
                             "precip_prob_pm", "precip_prob_eve", "wind_max_kmh", "sunrise", "sunset"))
    return SimpleNamespace(**(columns | values))


@pytest.fixture
def service():
    svc = TripForecastService(AsyncMock(), AsyncMock())
    svc._client, svc._trips, svc._stays, svc._legs = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
    svc._weather = FakeWeatherRepo()
    svc._settings = AsyncMock()
    svc._settings.get.return_value = TravelSettingsRead(airport_buffer_min=120, home_to_airport_min=45)
    svc._legs.get_legs.return_value = []
    svc._trips.get_trip.return_value = SimpleNamespace(start_date=date(2026, 12, 17), end_date=date(2026, 12, 19))
    svc._stays.get_stays.return_value = [_stay(lat=1.0, lng=2.0)]
    svc._client.fetch_range.return_value = {
        "temperature_2m_min": [1, 1, 1], "temperature_2m_max": [4, 4, 4], "precipitation_sum": [0, 5, 0]}
    return svc


@freeze_time("2026-12-10 12:00:00")
class TestService:
    async def test_rain_days_follow_the_setting(self, service):
        service._settings.get.return_value = TravelSettingsRead(airport_buffer_min=120, home_to_airport_min=45, rain_mm=10)
        result = await service.get_forecast(1)
        assert [d.rain for d in result.cities[0].days] == [False, False, False]

    async def test_forecast_for_each_stay_city_using_place_coordinates(self, service):
        result = await service.get_forecast(1)
        assert result.mode == "forecast" and result.available
        assert [d.rain for d in result.cities[0].days] == [False, True, False]
        service._client.geocode.assert_not_awaited()
        assert service._client.fetch_range.await_args.kwargs["archive"] is False

    async def test_each_city_only_gets_the_days_the_trip_is_there(self, service):
        service._stays.get_stays.return_value = [
            _stay("Beta", 1.0, 2.0, datetime(2026, 12, 17, 14), datetime(2026, 12, 18, 10)),
            _stay("Gamma", 3.0, 4.0, datetime(2026, 12, 18, 15), datetime(2026, 12, 19, 10)),
        ]
        result = await service.get_forecast(1)
        days = {c.city: [d.date.day for d in c.days] for c in result.cities}
        assert days == {"Beta": [17, 18], "Gamma": [18, 19]}

    async def test_a_city_in_two_separate_stays_skips_the_days_between(self, service):
        service._stays.get_stays.return_value = [
            _stay("Beta", 1.0, 2.0, datetime(2026, 12, 17, 14), datetime(2026, 12, 17, 20)),
            _stay("Beta", 1.0, 2.0, datetime(2026, 12, 19, 8), datetime(2026, 12, 19, 20)),
        ]
        result = await service.get_forecast(1)
        assert [d.date.day for d in result.cities[0].days] == [17, 19]

    async def test_cities_without_coordinates_are_geocoded_by_name(self, service):
        service._stays.get_stays.return_value = [_stay(lat=None)]
        service._client.geocode.return_value = {"latitude": 3.0, "longitude": 4.0}
        await service.get_forecast(1)
        service._client.geocode.assert_awaited_once_with("Beta, Testland")

    async def test_far_trips_read_the_archive_for_last_year(self, service):
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2027, 3, 1), end_date=date(2027, 3, 3))
        service._stays.get_stays.return_value = [_stay(lat=1.0, lng=2.0, check_in=datetime(2027, 3, 1, 14), check_out=datetime(2027, 3, 3, 10))]
        result = await service.get_forecast(1)
        assert result.mode == "climate"
        args = service._client.fetch_range.await_args
        assert args.args[2] == date(2026, 3, 1) and args.kwargs["archive"] is True
        assert result.cities[0].days[0].date == date(2027, 3, 1)

    async def test_weather_service_failure_degrades_to_a_message(self, service):
        service._client.fetch_range.side_effect = RuntimeError("503")
        result = await service.get_forecast(1)
        assert result.available is False and "not available" in result.message

    async def test_no_stays_and_no_legs_no_forecast(self, service):
        service._stays.get_stays.return_value = []
        assert (await service.get_forecast(1)).available is False

    async def test_trip_ends_get_their_own_tiles_and_layovers_none(self, service):
        service._legs.get_legs.return_value = [
            _leg("Alpha", "Omega", datetime(2026, 12, 17, 8), datetime(2026, 12, 17, 10)),
            _leg("Omega", "Alpha", datetime(2026, 12, 19, 18), datetime(2026, 12, 19, 20))]
        result = await service.get_forecast(1)
        days = {c.city: [d.date.day for d in c.days] for c in result.cities}
        assert days == {"Beta": [17, 18, 19], "Alpha": [17, 19]}  # the layover city Omega gets nothing

    async def test_origin_city_comes_first_and_destination_city_last(self, service):
        service._legs.get_legs.return_value = [_leg("Alpha", "Omega", datetime(2026, 12, 17, 8), datetime(2026, 12, 19, 10))]
        service._client.geocode.return_value = {"latitude": 3.0, "longitude": 4.0}
        result = await service.get_forecast(1)
        assert [c.city for c in result.cities] == ["Alpha", "Beta", "Omega"]

    async def test_a_home_city_at_both_ends_comes_first_before_the_stay_cities(self, service):
        service._legs.get_legs.return_value = [
            _leg("Alpha", "Omega", datetime(2026, 12, 17, 8), datetime(2026, 12, 17, 10)),
            _leg("Omega", "Alpha", datetime(2026, 12, 19, 18), datetime(2026, 12, 19, 20))]
        service._client.geocode.return_value = {"latitude": 3.0, "longitude": 4.0}
        result = await service.get_forecast(1)
        assert [c.city for c in result.cities] == ["Alpha", "Beta"]

    async def test_a_home_city_at_both_ends_is_one_row_without_stays(self, service):
        service._stays.get_stays.return_value = []
        service._legs.get_legs.return_value = [
            _leg("Alpha", "Omega", datetime(2026, 12, 17, 8), datetime(2026, 12, 17, 10)),
            _leg("Omega", "Alpha", datetime(2026, 12, 19, 18), datetime(2026, 12, 19, 20))]
        service._client.geocode.return_value = {"latitude": 3.0, "longitude": 4.0}
        result = await service.get_forecast(1)
        assert [(c.city, [d.date.day for d in c.days]) for c in result.cities] == [("Alpha", [17, 19])]

    async def test_an_end_city_that_is_a_stay_city_shares_its_row(self, service):
        service._legs.get_legs.return_value = [_leg("Alpha", "beta", datetime(2026, 12, 17, 8), datetime(2026, 12, 17, 10))]
        result = await service.get_forecast(1)
        assert [c.city for c in result.cities].count("Beta") == 1

    async def test_a_leg_end_without_a_city_gets_no_weather(self, service):
        service._legs.get_legs.return_value = [_leg("Alpha", None, datetime(2026, 12, 17, 8), datetime(2026, 12, 19, 10))]
        service._client.geocode.return_value = {"latitude": 3.0, "longitude": 4.0}
        result = await service.get_forecast(1)
        assert [c.city for c in result.cities] == ["Alpha", "Beta"]

    async def test_weather_is_saved_by_city_id(self, service):
        await service.get_forecast(1)
        assert {key[0] for key in service._weather.rows} == {city_ref("Beta").id}

    async def test_a_second_call_the_same_day_reads_the_table_not_open_meteo(self, service):
        await service.get_forecast(1)
        again = await service.get_forecast(1)
        assert service._client.fetch_range.await_count == 1
        assert [d.rain for d in again.cities[0].days] == [False, True, False]
        assert again.as_of == TODAY

    async def test_the_next_day_overwrites_the_saved_days(self, service):
        await service.get_forecast(1)
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [0, 0, 0], "temperature_2m_max": [9, 9, 9], "precipitation_sum": [0, 0, 0]}
        with freeze_time("2026-12-11 12:00:00"):
            result = await service.get_forecast(1)
        assert service._client.fetch_range.await_count == 2
        assert [d.max_c for d in result.cities[0].days] == [9, 9, 9] and result.as_of == date(2026, 12, 11)

    async def test_days_that_have_passed_keep_their_last_forecast(self, service):
        await service.get_forecast(1)
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [0, 0], "temperature_2m_max": [9, 9], "precipitation_sum": [0, 0]}
        with freeze_time("2026-12-18 12:00:00"):  # the 17th is over: only the 18th and 19th are refreshed
            result = await service.get_forecast(1)
        assert service._client.fetch_range.await_args.args[2] == date(2026, 12, 18)
        assert [(d.date.day, d.max_c) for d in result.cities[0].days] == [(17, 4), (18, 9), (19, 9)]

    async def test_a_finished_trip_is_served_from_the_table_without_open_meteo(self, service):
        await service.get_forecast(1)
        service._client.fetch_range.reset_mock()
        with freeze_time("2026-12-30 12:00:00"):
            result = await service.get_forecast(1)
        service._client.fetch_range.assert_not_awaited()
        assert result.finished and result.available and result.mode == "forecast"
        assert [d.max_c for d in result.cities[0].days] == [4, 4, 4]

    async def test_a_recent_finished_trip_with_nothing_saved_is_filled_once_from_the_normal_endpoint(self, service):
        with freeze_time("2026-12-30 12:00:00"):
            first = await service.get_forecast(1)
            again = await service.get_forecast(1)
        assert service._client.fetch_range.await_count == 1
        args = service._client.fetch_range.await_args
        assert args.args[2] == date(2026, 12, 17) and args.kwargs["archive"] is False  # recent: the normal endpoint, the trip's own dates
        assert first.finished and first.mode == "actual" and [d.max_c for d in again.cities[0].days] == [4, 4, 4]
        assert {r.source for r in service._weather.rows.values()} == {"actual"}

    async def test_an_old_finished_trip_is_filled_from_the_archive(self, service):
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2026, 12, 17), end_date=date(2026, 12, 19))
        with freeze_time("2027-06-30 12:00:00"):
            result = await service.get_forecast(1)
        assert service._client.fetch_range.await_args.kwargs["archive"] is True and result.mode == "actual"

    async def test_a_trip_straddling_the_reach_uses_the_archive_for_old_days_and_the_normal_endpoint_for_recent_ones(self, service):
        service._client.fetch_range.return_value = {"temperature_2m_min": [1], "temperature_2m_max": [4], "precipitation_sum": [0]}
        service._stays.get_stays.return_value = [_stay(lat=1.0, lng=2.0, check_in=datetime(2026, 12, 17, 14), check_out=datetime(2026, 12, 18, 10))]
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2026, 12, 17), end_date=date(2026, 12, 18))
        with freeze_time("2027-02-16 12:00:00"):  # 60 days back is 18 Dec: the 17th is older, the 18th is in reach
            result = await service.get_forecast(1)
        calls = [(c.args[2], c.kwargs["archive"]) for c in service._client.fetch_range.await_args_list]
        assert calls == [(date(2026, 12, 17), True), (date(2026, 12, 18), False)]
        assert [d.date.day for d in result.cities[0].days] == [17, 18]

    async def test_a_trip_two_months_old_already_reads_the_archive(self, service):
        """Open-Meteo's normal endpoint answers 200 with null values from about 67 days back, so stop asking it at 60."""
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2026, 12, 17), end_date=date(2026, 12, 19))
        with freeze_time("2027-02-27 12:00:00"):  # 72 days after the trip
            result = await service.get_forecast(1)
        assert service._client.fetch_range.await_args.kwargs["archive"] is True and result.mode == "actual"

    async def test_days_the_normal_endpoint_has_no_values_for_are_asked_from_the_archive(self, service):
        empty = {"temperature_2m_min": [None] * 3, "temperature_2m_max": [None] * 3, "precipitation_sum": [None] * 3}
        full = {"temperature_2m_min": [1, 1, 1], "temperature_2m_max": [6, 6, 6], "precipitation_sum": [0, 0, 0]}
        service._client.fetch_range.side_effect = [empty, full]
        with freeze_time("2026-12-30 12:00:00"):
            result = await service.get_forecast(1)
        assert [c.kwargs["archive"] for c in service._client.fetch_range.await_args_list] == [False, True]
        assert result.mode == "actual" and [d.max_c for d in result.cities[0].days] == [6, 6, 6]

    async def test_only_the_days_never_saved_are_backfilled_and_the_mode_is_mixed(self, service):
        await service.get_forecast(1)
        del service._weather.rows[city_ref("Beta").id, date(2026, 12, 18)]
        service._client.fetch_range.reset_mock()
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [0], "temperature_2m_max": [7], "precipitation_sum": [0]}
        with freeze_time("2026-12-30 12:00:00"):
            result = await service.get_forecast(1)
        args = service._client.fetch_range.await_args
        assert args.args[2] == date(2026, 12, 18) and args.args[3] == date(2026, 12, 18)
        assert result.mode == "mixed" and [d.max_c for d in result.cities[0].days] == [4, 7, 4]

    async def test_archive_days_without_values_are_not_saved_so_they_are_asked_again(self, service):
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [None, None, None], "temperature_2m_max": [None, None, None], "precipitation_sum": [None, None, None]}
        with freeze_time("2026-12-20 12:00:00"):
            result = await service.get_forecast(1)
        assert result.mode == "none" and service._weather.rows == {}

    async def test_archive_failure_on_a_finished_trip_hides_the_card_and_saves_nothing(self, service):
        service._client.fetch_range.side_effect = RuntimeError("503")
        with freeze_time("2026-12-30 12:00:00"):
            result = await service.get_forecast(1)
        assert result.available is False and result.mode == "none" and service._weather.rows == {}

    async def test_open_meteo_failure_serves_the_older_snapshot(self, service):
        await service.get_forecast(1)
        service._client.fetch_range.side_effect = RuntimeError("503")
        with freeze_time("2026-12-11 12:00:00"):
            result = await service.get_forecast(1)
        assert result.available and result.as_of == TODAY

    async def test_a_day_without_values_is_saved_and_shown_as_no_data(self, service):
        # Open-Meteo accepts the last forecast day but answers null for it.
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [1, 1, None], "temperature_2m_max": [4, 4, None], "precipitation_sum": [0, 5, None]}
        result = await service.get_forecast(1)
        assert [(d.date.day, d.status) for d in result.cities[0].days] == [(17, "ok"), (18, "ok"), (19, "no_data")]
        assert service._weather.rows[city_ref("Beta").id, date(2026, 12, 19)].max_c is None

    async def test_a_no_data_day_is_not_asked_again_the_same_day_but_is_the_next_day(self, service):
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [None] * 3, "temperature_2m_max": [None] * 3, "precipitation_sum": [None] * 3}
        await service.get_forecast(1)
        await service.get_forecast(1)
        assert service._client.fetch_range.await_count == 1
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [0] * 3, "temperature_2m_max": [9] * 3, "precipitation_sum": [0] * 3}
        with freeze_time("2026-12-11 12:00:00"):
            result = await service.get_forecast(1)
        assert [d.status for d in result.cities[0].days] == ["ok", "ok", "ok"]

    async def test_a_null_row_saved_earlier_is_shown_as_no_data(self, service):
        service._weather.rows[city_ref("Beta").id, date(2026, 12, 18)] = _saved_row(
            city_id=city_ref("Beta").id, day=date(2026, 12, 18), source="forecast", fetched_on=TODAY)
        result = await service.get_forecast(1)
        assert {d.date.day: d.status for d in result.cities[0].days}[18] == "no_data"

    async def test_days_beyond_the_forecast_reach_are_listed_as_out_of_range(self, service):
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2026, 12, 17), end_date=date(2026, 12, 29))
        service._stays.get_stays.return_value = [
            _stay("Beta", 1.0, 2.0, datetime(2026, 12, 17, 14), datetime(2026, 12, 25, 10)),
            _stay("Gamma", 3.0, 4.0, datetime(2026, 12, 26, 15), datetime(2026, 12, 28, 10))]
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [1] * 8, "temperature_2m_max": [4] * 8, "precipitation_sum": [0] * 8}
        result = await service.get_forecast(1)
        statuses = {c.city: [(d.date.day, d.status) for d in c.days] for c in result.cities}
        assert statuses["Beta"][-2:] == [(24, "ok"), (25, "out_of_range")]
        assert statuses["Gamma"] == [(26, "out_of_range"), (27, "out_of_range"), (28, "out_of_range")]
        assert {k[0] for k in service._weather.rows} == {city_ref("Beta").id}  # nothing is saved or asked for Gamma

    async def test_a_trip_entirely_beyond_the_reach_shows_only_out_of_range_days(self, service):
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2026, 12, 17), end_date=date(2026, 12, 29))
        service._stays.get_stays.return_value = [_stay("Beta", 1.0, 2.0, datetime(2026, 12, 26, 15), datetime(2026, 12, 27, 10))]
        result = await service.get_forecast(1)
        assert result.available and [d.status for d in result.cities[0].days] == ["out_of_range"] * 2
        service._client.fetch_range.assert_not_awaited()

    async def test_a_failure_with_nothing_saved_gives_the_message_not_out_of_range_tiles(self, service):
        service._client.fetch_range.side_effect = RuntimeError("503")
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2026, 12, 17), end_date=date(2026, 12, 29))
        service._stays.get_stays.return_value = [_stay("Beta", 1.0, 2.0, datetime(2026, 12, 18, 15), datetime(2026, 12, 28, 10))]
        result = await service.get_forecast(1)
        assert result.available is False and result.message == "The weather service is not available"

    async def test_a_finished_trip_fills_the_saved_null_days_from_the_archive(self, service):
        service._weather.rows[city_ref("Beta").id, date(2026, 12, 18)] = _saved_row(
            city_id=city_ref("Beta").id, day=date(2026, 12, 18), source="forecast", fetched_on=TODAY)
        service._client.fetch_range.return_value = {"temperature_2m_min": [2], "temperature_2m_max": [6], "precipitation_sum": [0]}
        with freeze_time("2026-12-30 12:00:00"):
            result = await service.get_forecast(1)
        day = {d.date.day: d for d in result.cities[0].days}[18]
        assert day.status == "ok" and day.max_c == 6

    async def test_the_forecast_is_not_asked_beyond_fourteen_days(self, service):
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2026, 12, 17), end_date=date(2026, 12, 29))
        service._stays.get_stays.return_value = [_stay(lat=1.0, lng=2.0, check_in=datetime(2026, 12, 17, 14), check_out=datetime(2026, 12, 29, 10))]
        await service.get_forecast(1)
        assert service._client.fetch_range.await_args.args[3] == date(2026, 12, 24)

    async def test_far_trips_save_climate_rows(self, service):
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2027, 3, 1), end_date=date(2027, 3, 3))
        service._stays.get_stays.return_value = [_stay(lat=1.0, lng=2.0, check_in=datetime(2027, 3, 1, 14), check_out=datetime(2027, 3, 3, 10))]
        await service.get_forecast(1)
        assert {r.source for r in service._weather.rows.values()} == {"climate"}

    async def test_unknown_trip(self, service):
        service._trips.get_trip.return_value = None
        assert await service.get_forecast(9) is None

    async def test_a_forecast_day_carries_probabilities_day_parts_and_its_label(self, service):
        service._client.fetch_range.return_value = {
            "time": ["2026-12-17", "2026-12-18", "2026-12-19"],
            "temperature_2m_min": [1, 1, 1], "temperature_2m_max": [15, 15, 15], "precipitation_sum": [0, 0, 0],
            "precipitation_probability_max": [10, 70, 40], "windspeed_10m_max": [10, 50, 10],
            "hourly": {"time": ["2026-12-18T08:00", "2026-12-18T20:00"], "precipitation_probability": [10, 70]},
        }
        result = await service.get_forecast(1)
        first, second, third = result.cities[0].days
        assert (first.label, first.windy, first.label_basis) == ("good", False, "probability")
        assert (second.label, second.windy, second.part_labels) == ("wet", True, {"am": "good", "eve": "wet"})
        assert third.label == "mixed" and third.part_labels == {}

    async def test_a_climate_day_is_labelled_from_precipitation_and_says_so(self, service):
        service._trips.get_trip.return_value = SimpleNamespace(start_date=date(2027, 3, 1), end_date=date(2027, 3, 1))
        service._stays.get_stays.return_value = [_stay(lat=1.0, lng=2.0, check_in=datetime(2027, 3, 1, 14), check_out=datetime(2027, 3, 1, 22))]
        service._client.fetch_range.return_value = {
            "temperature_2m_min": [1], "temperature_2m_max": [15], "precipitation_sum": [6]}
        [day] = (await service.get_forecast(1)).cities[0].days
        assert (day.label, day.label_basis, day.precip_prob_max) == ("wet", "precip_mm", None)

    async def test_the_label_limits_follow_the_settings(self, service):
        service._settings.get.return_value = TravelSettingsRead(
            airport_buffer_min=120, home_to_airport_min=45, wet_prob=90, mixed_prob=50, windy_kmh=60)
        service._client.fetch_range.return_value = {
            "time": ["2026-12-17"], "temperature_2m_min": [1], "temperature_2m_max": [15], "precipitation_sum": [0],
            "precipitation_probability_max": [70], "windspeed_10m_max": [50]}
        [day, *_] = (await service.get_forecast(1)).cities[0].days
        assert (day.label, day.windy) == ("mixed", False)
