from __future__ import annotations

from datetime import date
from typing import Any

import httpx

from app.integrations.http.retry import request_with_retry

_BASE_URL = "https://api.open-meteo.com/v1/forecast"
_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
_RANGE_DAILY = (
    "temperature_2m_max,temperature_2m_min,precipitation_sum,apparent_temperature_max,apparent_temperature_min,"
    "windspeed_10m_max,sunrise,sunset"
)
# Only the forecast endpoint has probabilities, the archive does not.
_FORECAST_DAILY = _RANGE_DAILY + ",precipitation_probability_max"


class OpenMeteoClient:
    """Thin async wrapper around the Open-Meteo REST APIs.

    Knows nothing about domain concepts (weather descriptions, advice) --
    only HTTP and Open-Meteo's wire format.
    """

    async def geocode(self, city: str) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                _GEOCODING_URL, params={"name": city, "count": 1, "language": "en"}
            )
            response.raise_for_status()
        results = response.json().get("results", [])
        return results[0] if results else None

    async def search(self, name: str, count: int = 10, country_code: str | None = None) -> list[dict[str, Any]]:
        """Up to `count` places named `name`, best match first; `country_code` (ISO alpha-2) limits them to a country."""
        params: dict[str, Any] = {"name": name, "count": count, "language": "en"}
        if country_code:
            params["countryCode"] = country_code
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(_GEOCODING_URL, params=params)
            response.raise_for_status()
        return response.json().get("results", []) or []

    async def fetch_daily(self, lat: float, lon: float, timezone: str, for_date: date) -> dict[str, Any]:
        params = {
            "latitude": lat,
            "longitude": lon,
            "daily": "temperature_2m_max,temperature_2m_min,apparent_temperature_max,precipitation_probability_max,windspeed_10m_max,weathercode",
            "timezone": timezone,
            "start_date": for_date.isoformat(),
            "end_date": for_date.isoformat(),
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await request_with_retry(client, "GET", _BASE_URL, params=params)
        return response.json()["daily"]

    async def fetch_current(self, lat: float, lon: float) -> dict[str, Any]:
        params = {
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,precipitation,wind_speed_10m,weather_code",
            "timezone": "auto",
        }
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await request_with_retry(client, "GET", _BASE_URL, params=params, max_attempts=2, backoff_seconds=0.5)
        return response.json()["current"]

    async def fetch_range(self, lat: float, lon: float, start: date, end: date, archive: bool = False) -> dict[str, Any]:
        """Daily weather for a date range, column-wise: the forecast, or past days from the archive.

        The forecast also carries the hourly rain probability under `hourly` (times are local to the place); the
        archive has no probabilities, so its result has no `hourly`.
        """
        params = {
            "latitude": lat, "longitude": lon, "daily": _RANGE_DAILY if archive else _FORECAST_DAILY, "timezone": "auto",
            "start_date": start.isoformat(), "end_date": end.isoformat(),
        }
        if not archive:
            params["hourly"] = "precipitation_probability"
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await request_with_retry(client, "GET", _ARCHIVE_URL if archive else _BASE_URL, params=params)
        payload = response.json()
        daily = payload["daily"]
        if payload.get("hourly"):
            daily = {**daily, "hourly": payload["hourly"]}
        return daily
