from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.culture.constants import normalize_name
from app.features.culture.favourites.schemas import FavouriteFilters
from app.features.culture.favourites.tables import Favourite


class FavouriteRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_favourite(self, favourite_id: int) -> Favourite | None:
        return await self._session.get(Favourite, favourite_id)

    async def get_favourite_by_name(self, kinds: tuple[str, ...], normalized_name: str) -> Favourite | None:
        stmt = (
            select(Favourite)
            .where(Favourite.kind.in_(kinds), Favourite.normalized_name == normalized_name)
            .order_by(Favourite.id)
            .limit(1)
        )
        return (await self._session.scalars(stmt)).first()

    async def get_favourites_of_kinds(self, kinds: tuple[str, ...]) -> list[Favourite]:
        stmt = select(Favourite).where(Favourite.kind.in_(kinds)).order_by(Favourite.id)
        return list((await self._session.scalars(stmt)).all())

    async def get_favourites(self, filters: FavouriteFilters) -> list[Favourite]:
        stmt = select(Favourite)
        if filters.state == "active":
            stmt = stmt.where(Favourite.state != "removed")
        elif filters.state != "all":
            stmt = stmt.where(Favourite.state == filters.state)
        if filters.kind:
            stmt = stmt.where(Favourite.kind == filters.kind)
        if filters.rating:
            stmt = stmt.where(Favourite.rating == filters.rating)
        if filters.category:
            stmt = stmt.where(or_(Favourite.categories.is_(None), Favourite.categories.contains([filters.category])))
        if filters.family is not None:
            stmt = stmt.where(Favourite.family.is_(filters.family))
        if filters.source:
            stmt = stmt.where(Favourite.source == filters.source)
        if filters.q:
            stmt = stmt.where(Favourite.normalized_name.contains(normalize_name(filters.q), autoescape=True))
        # Suggestions are reviewed best first; everything else reads alphabetically.
        if filters.state == "suggested":
            stmt = stmt.order_by(Favourite.score.desc().nulls_last(), Favourite.normalized_name, Favourite.id)
        else:
            stmt = stmt.order_by(Favourite.normalized_name, Favourite.id)
        stmt = stmt.offset(filters.offset).limit(filters.limit)
        return list((await self._session.scalars(stmt)).all())

    async def create_favourite(self, fields: dict[str, Any]) -> Favourite:
        favourite = Favourite(**fields)
        self._session.add(favourite)
        await self._session.commit()
        await self._session.refresh(favourite)
        return favourite

    async def update_favourite(self, favourite: Favourite, changes: dict[str, Any]) -> Favourite:
        for key, value in changes.items():
            setattr(favourite, key, value)
        await self._session.commit()
        await self._session.refresh(favourite)
        return favourite

    async def save_import(self, new: list[dict[str, Any]], changed: list[tuple[Favourite, dict[str, Any]]]) -> None:
        """An import's rows in one transaction."""
        self._session.add_all([Favourite(**fields) for fields in new])
        for favourite, changes in changed:
            for key, value in changes.items():
                setattr(favourite, key, value)
        await self._session.commit()

    async def delete_imported(self, source: str) -> int:
        """Delete what only an import put there, and forget the provider's ids and scores on the rest."""
        result = await self._session.execute(delete(Favourite).where(Favourite.source == source))
        await self._session.execute(
            update(Favourite).where(Favourite.external_id.is_not(None)).values(external_id=None, score=None)
        )
        await self._session.commit()
        return result.rowcount
