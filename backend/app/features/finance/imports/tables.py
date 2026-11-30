from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Table, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from typing import TYPE_CHECKING, List, Optional
from datetime import date, datetime
from decimal import Decimal

from app.db.base import Base

if TYPE_CHECKING:
    from app.features.finance.tags.tables import FinanceTag


# Tags every matching rule adds to an imported row (additive, unlike the first-match-wins fields).
import_rules_tags = Table(
    "import_rules_tags",
    Base.metadata,
    Column("rule_id", Integer, ForeignKey("finance.import_rules.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("finance.tags.id", ondelete="CASCADE"), primary_key=True),
    schema="finance",
)


class ImportBatch(Base):
    __tablename__ = "import_batches"
    __table_args__ = {"schema": "finance"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("finance.accounts.id", ondelete="RESTRICT"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    source_file: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    stored_file: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    closing_balance: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    inserted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class ImportRule(Base):
    __tablename__ = "import_rules"
    __table_args__ = {"schema": "finance"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # Conditions, all ANDed; NULL means any. A rule needs at least one of pattern, amount, account or dates.
    pattern: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    account_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("finance.accounts.id", ondelete="CASCADE"), nullable=True
    )
    date_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    date_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    direction: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="auto")
    # Match precedence: rules are checked in ascending position order, first match wins.
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    merchant: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    category_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("finance.categories.id", ondelete="SET NULL"), nullable=True
    )
    transfer_account_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("finance.accounts.id", ondelete="CASCADE"), nullable=True
    )
    installment_plan_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("finance.installment_plans.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    tags: Mapped[List["FinanceTag"]] = relationship(
        "app.features.finance.tags.tables.FinanceTag", secondary=import_rules_tags, lazy="selectin"
    )


# The relationship above names FinanceTag as a string: load it so this module works when imported alone.
import app.features.finance.tags.tables  # noqa: E402,F401
