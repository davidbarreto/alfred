from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.features.travel.profile.schemas import TravelBudgetFacts


class CultureBudgetRead(BaseModel):
    """The year's events money. `budget_eur` and `left_eur` are null when the tag has no budget."""

    year: int
    tag: str
    # The days counted: the year's first and last budget months.
    from_date: date
    to_date: date
    budget_eur: Decimal | None = None
    # Every expense carrying the tag, linked to an event or not.
    spent_eur: Decimal = Decimal("0.00")
    # Booked shows of the year with no charge linked to their visit yet.
    committed_eur: Decimal = Decimal("0.00")
    left_eur: Decimal | None = None
    # Booked shows with no charge and no price, so missing from committed_eur.
    unpriced_booked: int = 0
    # The travel money, asked for when the show is away.
    travel: TravelBudgetFacts | None = None
