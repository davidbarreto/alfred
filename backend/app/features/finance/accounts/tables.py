from sqlalchemy import Boolean, Date, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import Optional, List, TYPE_CHECKING
from datetime import date
from decimal import Decimal

from app.db.base import Base

if TYPE_CHECKING:
    from app.features.finance.transactions.tables import Transaction
    from app.features.finance.recurring_transactions.tables import RecurringTransaction


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = {"schema": "finance"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="EUR")
    balance: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    institution: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    credit_limit: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    opening_balance: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    opening_balance_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    interest_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 3), nullable=True)
    auto_mirror_transfers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    transactions: Mapped[List["Transaction"]] = relationship(
        "Transaction",
        back_populates="account",
        foreign_keys="Transaction.account_id",
        passive_deletes=True,
    )
    recurring_transactions: Mapped[List["RecurringTransaction"]] = relationship(
        "RecurringTransaction", back_populates="account", passive_deletes=True
    )


# The relationships above name these classes as strings: load them so this module works when imported alone.
import app.features.finance.transactions.tables  # noqa: E402,F401
import app.features.finance.recurring_transactions.tables  # noqa: E402,F401
