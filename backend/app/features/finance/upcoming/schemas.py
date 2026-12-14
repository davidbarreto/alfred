from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class KnownExpense(BaseModel):
    """One thing Alfred knows is coming. `amount` is an estimate (None = no basis to price it) and `basis` says how it
    was reached, so the advisor never presents a guess as a fact."""

    kind: str  # trip | birthday
    label: str
    date: date
    amount: Decimal | None = None
    already_charged: Decimal | None = None
    basis: str


class UpcomingMonthTotal(BaseModel):
    period: str  # YYYY-MM
    total: Decimal


class UpcomingResponse(BaseModel):
    currency: str = "EUR"
    as_of: date
    months: int
    items: list[KnownExpense]
    monthly_totals: list[UpcomingMonthTotal]
    priced_total: Decimal
    unpriced_count: int
    notes: list[str] = Field(default_factory=list)
