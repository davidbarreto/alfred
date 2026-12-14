import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.affordability.schemas import WishlistAffordability
from app.features.finance.projection.service import ProjectionService
from app.features.organizer.shopping.schemas import WishlistItemFilters
from app.features.organizer.shopping.service import ShoppingService

logger = logging.getLogger(__name__)

_MAX_ITEMS = 50


class AffordabilityService:
    """Ranks the wishlist by what each item does to the goals' pace: the projection with the price as a one-off,
    compared with the base run. Each item is judged alone, never as a basket."""

    def __init__(self, session: AsyncSession) -> None:
        self._projection = ProjectionService(session)
        self._shopping = ShoppingService(session)

    async def wishlist(self) -> WishlistAffordability:
        wishes = await self._shopping.list_wishes(WishlistItemFilters(category_id=None, limit=_MAX_ITEMS))
        effects, notes = await self._projection.compare_purchases([(w.name, w.estimated_price) for w in wishes])
        order = {"fits": 0, "delays": 1, "unpriced": 2, "unknown": 3}
        effects.sort(key=lambda e: (order[e.verdict], e.price if e.price is not None else 0))
        if len(wishes) == _MAX_ITEMS:
            notes = [*notes, f"Only the first {_MAX_ITEMS} wishlist items are checked."]
        logger.debug("Wishlist affordability: items=%d", len(effects))
        return WishlistAffordability(items=effects, notes=notes)
