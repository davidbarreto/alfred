from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.travel.travelers.tables import TripTraveler


class TravelerRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_traveler(self, traveler_id: int) -> TripTraveler | None:
        return await self._session.get(TripTraveler, traveler_id)

    async def get_travelers(self, trip_id: int) -> list[TripTraveler]:
        stmt = select(TripTraveler).where(TripTraveler.trip_id == trip_id).order_by(TripTraveler.id)
        return list((await self._session.scalars(stmt)).all())

    async def create_traveler(self, data: dict[str, Any]) -> TripTraveler:
        traveler = TripTraveler(**data)
        self._session.add(traveler)
        await self._session.commit()
        await self._session.refresh(traveler)
        return traveler

    async def update_traveler(self, traveler: TripTraveler, data: dict[str, Any]) -> TripTraveler:
        for field, value in data.items():
            setattr(traveler, field, value)
        await self._session.commit()
        await self._session.refresh(traveler)
        return traveler

    async def delete_traveler(self, traveler: TripTraveler) -> None:
        await self._session.delete(traveler)
        await self._session.commit()
