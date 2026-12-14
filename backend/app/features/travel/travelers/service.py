import logging
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.travel.errors import TravelNotFoundError
from app.features.travel.travelers.repository import TravelerRepository
from app.features.travel.travelers.schemas import TravelerCreate, TravelerRead, TravelerUpdate, age_on_trip
from app.features.travel.travelers.tables import TripTraveler
from app.features.travel.trips.repository import TripRepository

logger = logging.getLogger(__name__)


def _read(traveler: TripTraveler, trip_start: date) -> TravelerRead:
    read = TravelerRead.model_validate(traveler)
    read.age_on_trip = age_on_trip(traveler.age, traveler.birth_year, trip_start)
    return read


class TravelerService:
    def __init__(self, session: AsyncSession):
        self._repo = TravelerRepository(session)
        self._trip_repo = TripRepository(session)

    async def get_travelers(self, trip_id: int) -> list[TravelerRead]:
        trip = await self._trip_repo.get_trip(trip_id)
        if trip is None:
            raise TravelNotFoundError(f"Trip {trip_id} not found")
        travelers = await self._repo.get_travelers(trip_id)
        logger.debug("Travelers listed: trip_id=%d count=%d", trip_id, len(travelers))
        return [_read(t, trip.start_date) for t in travelers]

    async def get_traveler(self, traveler_id: int) -> TravelerRead | None:
        traveler = await self._repo.get_traveler(traveler_id)
        if traveler is None:
            return None
        trip = await self._trip_repo.get_trip(traveler.trip_id)
        return _read(traveler, trip.start_date)

    async def create_traveler(self, data: TravelerCreate) -> TravelerRead:
        trip = await self._trip_repo.get_trip(data.trip_id)
        if trip is None:
            raise TravelNotFoundError(f"Trip {data.trip_id} not found")
        traveler = await self._repo.create_traveler(data.model_dump())
        logger.info("Traveler added: id=%d trip_id=%d", traveler.id, traveler.trip_id)
        return _read(traveler, trip.start_date)

    async def update_traveler(self, traveler_id: int, data: TravelerUpdate) -> TravelerRead | None:
        traveler = await self._repo.get_traveler(traveler_id)
        if traveler is None:
            logger.debug("Traveler update: id=%d not found", traveler_id)
            return None
        changes = data.model_dump(exclude_unset=True)
        for field in ("label", "needs"):
            if field in changes and changes[field] is None:
                raise ValueError(f"{field} cannot be null")
        # An age and a birth year never coexist: setting one replaces the other.
        if changes.get("age") is not None:
            changes["birth_year"] = None
        elif changes.get("birth_year") is not None:
            changes["age"] = None
        traveler = await self._repo.update_traveler(traveler, changes)
        logger.info("Traveler updated: id=%d fields=%s", traveler_id, list(changes.keys()))
        trip = await self._trip_repo.get_trip(traveler.trip_id)
        return _read(traveler, trip.start_date)

    async def delete_traveler(self, traveler_id: int) -> bool:
        traveler = await self._repo.get_traveler(traveler_id)
        if traveler is None:
            return False
        await self._repo.delete_traveler(traveler)
        logger.info("Traveler deleted: id=%d trip_id=%d", traveler_id, traveler.trip_id)
        return True
