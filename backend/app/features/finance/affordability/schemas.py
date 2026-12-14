from pydantic import BaseModel, Field

from app.features.finance.projection.schemas import PurchaseEffect


class WishlistAffordability(BaseModel):
    """Each priced wishlist item bought on its own today, and what it does to the plan's milestones."""

    items: list[PurchaseEffect]
    notes: list[str] = Field(default_factory=list)
