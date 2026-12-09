import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, SmallInteger, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import LocalDateTime


class StudyPracticeLog(Base):
    """One practice session of an item. `done_at` is local and backdatable; `value` is e.g. BPM or solve minutes."""

    __tablename__ = "practice_logs"
    __table_args__ = (
        CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 4", name="ck_study_practice_logs_rating"),
        CheckConstraint(
            "source IN ('telegram', 'portal', 'session', 'mcp', 'sync', 'grader')",
            name="ck_study_practice_logs_source",
        ),
        Index("ix_study_practice_logs_item_done", "item_id", "done_at"),
        {"schema": "study"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("study.plan_items.id", ondelete="RESTRICT"), nullable=False)
    done_at: Mapped[datetime.datetime] = mapped_column(LocalDateTime, nullable=False, index=True)
    minutes: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    value: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    rating: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
