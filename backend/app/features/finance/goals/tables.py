from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

GOAL_KINDS = ("buffer", "pay_off", "save")
GOAL_STATUSES = ("active", "achieved", "archived")


class Goal(Base):
    """A financial goal. `buffer` is the emergency fund (its balance is read from the planning settings' accounts),
    `pay_off` clears a loan (`loan_id`) and `save` grows a dedicated account (`account_id`) to `target_amount`."""

    __tablename__ = "goals"
    __table_args__ = {"schema": "finance"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    target_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    target_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    account_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("finance.accounts.id", ondelete="SET NULL"), nullable=True
    )
    loan_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("finance.loans.id", ondelete="CASCADE"), nullable=True
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)


class GoalPlan(Base):
    """The monthly contribution chosen for a goal. One plan is active per goal; setting a new one deactivates the
    old, which stays as history."""

    __tablename__ = "goal_plans"
    __table_args__ = {"schema": "finance"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    goal_id: Mapped[int] = mapped_column(Integer, ForeignKey("finance.goals.id", ondelete="CASCADE"), nullable=False)
    monthly_contribution: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    assumptions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)
