import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.culture.constants import normalize_name
from app.features.culture.favourites.repository import FavouriteRepository
from app.features.culture.favourites.schemas import (
    FavouriteCreate, FavouriteFilters, FavouriteRead, FavouriteUpdate, FavouriteUpsert,
)

logger = logging.getLogger(__name__)

# Fields an update cannot clear.
_NOT_NULL = ("name", "kind", "rating", "state", "family")


class FavouriteConflictError(Exception):
    """Another favourite of that kind already has the name."""


class FavouriteService:
    def __init__(self, session: AsyncSession) -> None:
        self._repo = FavouriteRepository(session)

    async def get_favourites(self, filters: FavouriteFilters) -> list[FavouriteRead]:
        return [FavouriteRead.model_validate(f) for f in await self._repo.get_favourites(filters)]

    async def get_favourite(self, favourite_id: int) -> FavouriteRead | None:
        favourite = await self._repo.get_favourite(favourite_id)
        if favourite is None:
            logger.debug("Favourite read: id=%d not found", favourite_id)
            return None
        return FavouriteRead.model_validate(favourite)

    async def add_favourite(self, data: FavouriteCreate) -> FavouriteUpsert:
        """Add a favourite, or apply the user's words to the one already there (confirming or bringing it back).

        The scout never changes an existing one, so what the user removed stays removed.
        """
        normalized = normalize_name(data.name)
        manual = data.source == "manual"
        existing = await self._repo.get_favourite_by_name((data.kind,), normalized)
        given = data.model_dump(include={"categories", "rating", "family"}, exclude_none=True)
        if existing is None:
            favourite = await self._repo.create_favourite({
                "kind": data.kind, "name": data.name, "normalized_name": normalized, "source": data.source,
                "state": "confirmed" if manual else "suggested", **given,
            })
            logger.info("Favourite created: id=%d kind=%s name=%r", favourite.id, favourite.kind, favourite.name)
            return FavouriteUpsert(created=True, favourite=FavouriteRead.model_validate(favourite))
        if manual:
            changes = {**given, "state": "confirmed", "source": "manual"}
            existing = await self._repo.update_favourite(existing, changes)
            logger.info("Favourite updated: id=%d fields=%s", existing.id, list(changes))
        return FavouriteUpsert(created=False, favourite=FavouriteRead.model_validate(existing))

    async def update_favourite(self, favourite_id: int, data: FavouriteUpdate) -> FavouriteRead | None:
        favourite = await self._repo.get_favourite(favourite_id)
        if favourite is None:
            logger.debug("Favourite update: id=%d not found", favourite_id)
            return None
        changes = data.model_dump(exclude_unset=True)
        for field in _NOT_NULL:
            if field in changes and changes[field] is None:
                raise ValueError(f"{field} cannot be null")
        if not changes:
            return FavouriteRead.model_validate(favourite)
        name = changes.get("name", favourite.name)
        kind = changes.get("kind", favourite.kind)
        if "name" in changes or "kind" in changes:
            changes["normalized_name"] = normalize_name(name)
            other = await self._repo.get_favourite_by_name((kind,), changes["normalized_name"])
            if other is not None and other.id != favourite_id:
                raise FavouriteConflictError(f"A {kind} called {other.name!r} already exists (id {other.id})")
        # The user's own judgement: the row stops being an import's, so disconnecting does not delete it.
        changes["source"] = "manual"
        try:
            favourite = await self._repo.update_favourite(favourite, changes)
        except IntegrityError as exc:
            raise FavouriteConflictError(f"A {kind} called {name!r} already exists") from exc
        logger.info("Favourite updated: id=%d fields=%s", favourite_id, list(changes))
        return FavouriteRead.model_validate(favourite)

    async def remove_favourite(self, favourite_id: int) -> FavouriteRead | None:
        """Keeps the row as `removed`, so no import or scout brings it back."""
        return await self.update_favourite(favourite_id, FavouriteUpdate(state="removed"))
