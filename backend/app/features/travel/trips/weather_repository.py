from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.travel.trips.tables import TripWeather


_UPDATED = (
    "min_c", "max_c", "precip_mm", "feels_min_c", "feels_max_c", "precip_prob_max", "precip_prob_am", "precip_prob_pm",
    "precip_prob_eve", "wind_max_kmh", "sunrise", "sunset", "source", "fetched_on",
)


class TripWeatherRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_weather(self, trip_id: int) -> list[TripWeather]:
        stmt = select(TripWeather).where(TripWeather.trip_id == trip_id).order_by(TripWeather.city_id, TripWeather.day)
        return list((await self._session.scalars(stmt)).all())

    async def upsert_weather(self, trip_id: int, rows: list[dict[str, Any]]) -> None:
        """Insert the days, overwriting any already saved for the same trip, city and day."""
        if not rows:
            return
        stmt = insert(TripWeather).values([{"trip_id": trip_id, **row} for row in rows])
        stmt = stmt.on_conflict_do_update(
            constraint="uq_travel_trip_weather_day",
            set_={col: getattr(stmt.excluded, col) for col in _UPDATED}
            | {"updated_at": func.now()},
        )
        await self._session.execute(stmt)
        await self._session.commit()
