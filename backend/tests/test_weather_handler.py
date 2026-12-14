from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException

from app.assistant.commands.handlers.weather import handle_weather
from app.features.briefing.schemas import WeatherForecast
from app.features.core.weather_settings.schemas import WeatherPlace
from app.integrations.open_meteo.provider import OpenMeteoProvider

_FORECAST = WeatherForecast(
    temperature_max_c=20, temperature_min_c=12, feels_like_max_c=19, precipitation_probability=10,
    wind_speed_max_kmh=8, description="Clear sky", advice=[],
)


_TODAY = date(2026, 12, 1)


def _upstream_error(status_code):
    request = httpx.Request("GET", "https://example.test/forecast")
    return httpx.HTTPStatusError("boom", request=request, response=httpx.Response(status_code, request=request))


@pytest.fixture(autouse=True)
def today():
    with patch("app.assistant.commands.handlers.weather.local_today", return_value=_TODAY):
        yield


@pytest.fixture
def client():
    with patch("app.assistant.commands.handlers.weather._client") as client:
        client.get_forecast_for_city = AsyncMock(return_value=(_FORECAST, "Lisbon, PT"))
        client.get_forecast_at = AsyncMock(return_value=_FORECAST)
        yield client


class TestHandleWeather:
    async def test_a_named_place_is_looked_up_by_name(self, client):
        result = await handle_weather("current", {"location": "Lisbon", "date": "2026-12-01"})

        client.get_forecast_for_city.assert_awaited_once_with("Lisbon", date(2026, 12, 1))
        assert (result["location"], result["location_inferred"]) == ("Lisbon, PT", False)

    async def test_without_a_place_the_weather_place_is_used(self, client):
        places = AsyncMock()
        places.resolve.return_value = WeatherPlace(source="home", label="Home", latitude=38.7, longitude=-9.1)

        result = await handle_weather("current", {"date": "2026-12-01"}, places)

        client.get_forecast_at.assert_awaited_once_with(38.7, -9.1, date(2026, 12, 1))
        assert (result["location"], result["location_inferred"]) == ("Home", True)

    async def test_without_any_place_it_says_how_to_set_one(self, client):
        places = AsyncMock()
        places.resolve.return_value = None

        with pytest.raises(HTTPException) as exc:
            await handle_weather("current", {}, places)

        assert exc.value.status_code == 404 and "Home place" in exc.value.detail
        client.get_forecast_at.assert_not_awaited()

    async def test_unknown_command(self, client):
        with pytest.raises(HTTPException):
            await handle_weather("tomorrow", {})


class TestForecastRange:
    @staticmethod
    def _assert_out_of_range(exc):
        assert exc.value.status_code == 400
        assert "forecast range" in exc.value.detail and "travel_trip forecast" in exc.value.detail

    async def test_a_date_past_the_range_is_refused_without_asking(self, client):
        day = _TODAY + timedelta(days=16)

        with pytest.raises(HTTPException) as exc:
            await handle_weather("current", {"location": "Lisbon", "date": day.isoformat()})

        self._assert_out_of_range(exc)
        client.get_forecast_for_city.assert_not_awaited()

    async def test_the_last_day_in_range_is_asked(self, client):
        day = _TODAY + timedelta(days=15)

        await handle_weather("current", {"location": "Lisbon", "date": day.isoformat()})

        client.get_forecast_for_city.assert_awaited_once_with("Lisbon", day)

    async def test_a_date_the_service_rejects_is_refused(self, client):
        client.get_forecast_for_city.side_effect = _upstream_error(400)

        with pytest.raises(HTTPException) as exc:
            await handle_weather("current", {"location": "Lisbon", "date": "2026-01-01"})

        self._assert_out_of_range(exc)

    async def test_other_service_failures_are_not_called_out_of_range(self, client):
        client.get_forecast_for_city.side_effect = _upstream_error(503)

        with pytest.raises(httpx.HTTPStatusError):
            await handle_weather("current", {"location": "Lisbon"})

    async def test_a_day_the_service_has_no_values_for_is_refused(self):
        wire = AsyncMock()
        wire.geocode.return_value = {"name": "Lisbon", "latitude": 38.7, "longitude": -9.1}
        wire.fetch_daily.return_value = {
            "temperature_2m_max": [None], "temperature_2m_min": [None], "apparent_temperature_max": [None],
            "precipitation_probability_max": [None], "windspeed_10m_max": [None], "weathercode": [None],
        }

        with patch("app.assistant.commands.handlers.weather._client", OpenMeteoProvider(wire)):
            with pytest.raises(HTTPException) as exc:
                await handle_weather("current", {"location": "Lisbon", "date": "2026-12-16"})

        self._assert_out_of_range(exc)
