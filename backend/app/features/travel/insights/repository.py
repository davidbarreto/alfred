from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.location.cities.tables import City
from app.features.location.places.tables import Place
from app.features.travel.legs.tables import Leg
from app.features.travel.stays.tables import Stay
from app.features.travel.trips.tables import Trip
from app.features.travel.visits.tables import Visit


class TravelInsightsRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_trips(self, include_upcoming: bool, today: date) -> list[Trip]:
        """Trips that have started (ongoing and past), or every trip with `include_upcoming`, oldest first."""
        stmt = select(Trip).order_by(Trip.start_date, Trip.id)
        if not include_upcoming:
            stmt = stmt.where(Trip.start_date <= today)
        return list((await self._session.scalars(stmt)).all())

    async def get_stays(self, trip_ids: list[int]) -> list:
        """Rows (trip_id, place_id, city_id, country_id, check_in_at, check_out_at, timezone) of the trips' stays."""
        if not trip_ids:
            return []
        stmt = (
            select(
                Stay.trip_id, Stay.place_id, Place.city_id, City.country_id, Stay.check_in_at, Stay.check_out_at,
                Stay.timezone,
            )
            .join(Place, Place.id == Stay.place_id)
            .join(City, City.id == Place.city_id)
            .where(Stay.trip_id.in_(trip_ids))
        )
        return list((await self._session.execute(stmt)).all())

    async def get_visited_visits(self, trip_ids: list[int]) -> list:
        """Rows (trip_id, place_id, city_id, country_id) of the trips' visited visits."""
        if not trip_ids:
            return []
        stmt = (
            select(Visit.trip_id, Visit.place_id, Place.city_id, City.country_id)
            .join(Place, Place.id == Visit.place_id)
            .join(City, City.id == Place.city_id)
            .where(Visit.trip_id.in_(trip_ids), Visit.status == "visited")
        )
        return list((await self._session.execute(stmt)).all())

    async def get_leg_modes(self, trip_ids: list[int]) -> list:
        """Rows (trip_id, mode), one per leg of the trips."""
        if not trip_ids:
            return []
        stmt = select(Leg.trip_id, Leg.mode).where(Leg.trip_id.in_(trip_ids))
        return list((await self._session.execute(stmt)).all())
