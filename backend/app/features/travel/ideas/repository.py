from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.location.cities.tables import City
from app.features.travel.ideas.schemas import IdeaFilters
from app.features.travel.ideas.tables import TripIdea, TripIdeaPrice, trip_ideas_cities, trip_ideas_tags
from app.features.travel.tags.tables import TravelTag

_ACTIVE = ("idea", "shortlisted")


class IdeaRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_idea(self, idea_id: int) -> TripIdea | None:
        return await self._session.get(TripIdea, idea_id)

    async def get_ideas(self, filters: IdeaFilters) -> list[TripIdea]:
        """Every idea matching the filters, newest change first; the target filter and paging are the service's, since
        a target is met or not by computed figures."""
        stmt = select(TripIdea)
        if filters.status == "active":
            stmt = stmt.where(TripIdea.status.in_(_ACTIVE))
        elif filters.status != "all":
            stmt = stmt.where(TripIdea.status == filters.status)
        if filters.strategy:
            stmt = stmt.where(TripIdea.strategy == filters.strategy)
        if filters.season:
            stmt = stmt.where(TripIdea.season == filters.season)
        if filters.year:
            stmt = stmt.where(TripIdea.year == filters.year)
        if filters.city:
            stmt = stmt.where(TripIdea.id.in_(
                select(trip_ideas_cities.c.idea_id).where(trip_ideas_cities.c.city_id == filters.city)
            ))
        for name in filters.tag or []:
            stmt = stmt.where(TripIdea.id.in_(
                select(trip_ideas_tags.c.idea_id).join(TravelTag, TravelTag.id == trip_ideas_tags.c.tag_id)
                .where(func.lower(TravelTag.name) == name.strip().lower())
            ))
        stmt = stmt.order_by(TripIdea.updated_at.desc(), TripIdea.id.desc())
        return list((await self._session.scalars(stmt)).all())

    async def get_ideas_for_city(self, city_id: int) -> list[TripIdea]:
        stmt = (
            select(TripIdea)
            .where(TripIdea.id.in_(select(trip_ideas_cities.c.idea_id).where(trip_ideas_cities.c.city_id == city_id)))
            .order_by(TripIdea.updated_at.desc(), TripIdea.id.desc())
        )
        return list((await self._session.scalars(stmt)).all())

    async def get_booked_without_trip(self) -> list[TripIdea]:
        stmt = select(TripIdea).where(TripIdea.status == "booked", TripIdea.trip_id.is_(None))
        return list((await self._session.scalars(stmt)).all())

    async def create_idea(self, fields: dict[str, Any], cities: list[City], tags: list[TravelTag]) -> TripIdea:
        idea = TripIdea(**fields)
        idea.cities = cities
        idea.tags = tags
        self._session.add(idea)
        await self._session.commit()
        await self._session.refresh(idea)
        return idea

    async def update_idea(
        self, idea: TripIdea, changes: dict[str, Any], cities: list[City] | None, tags: list[TravelTag] | None
    ) -> TripIdea:
        for key, value in changes.items():
            setattr(idea, key, value)
        if cities is not None:
            idea.cities = cities
        if tags is not None:
            idea.tags = tags
        await self._session.commit()
        await self._session.refresh(idea)
        return idea

    async def delete_idea(self, idea: TripIdea) -> None:
        await self._session.delete(idea)
        await self._session.commit()

    async def create_price(self, fields: dict[str, Any]) -> TripIdeaPrice:
        price = TripIdeaPrice(**fields)
        self._session.add(price)
        await self._session.commit()
        await self._session.refresh(price)
        return price

    async def get_price(self, price_id: int) -> TripIdeaPrice | None:
        return await self._session.get(TripIdeaPrice, price_id)

    async def delete_price(self, price: TripIdeaPrice) -> None:
        await self._session.delete(price)
        await self._session.commit()
