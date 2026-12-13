from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Loan(Base):
    """A loan's terms. The balance, interest split and payoff date are computed from them (see `amortization.py`),
    never stored; `balance_left` / `balance_as_of` is an optional anchor copied from the lender's statement."""

    __tablename__ = "loans"
    __table_args__ = {"schema": "finance"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    lender: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    principal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    annual_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)
    apr: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 3), nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    term_months: Mapped[int] = mapped_column(Integer, nullable=False)
    monthly_payment: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    early_repayment_fee_percent: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    balance_left: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    balance_as_of: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    payment_recurring_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("finance.recurring_transactions.id", ondelete="SET NULL"), nullable=True
    )
    payment_category_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("finance.categories.id", ondelete="SET NULL"), nullable=True
    )
    payment_merchant_pattern: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
