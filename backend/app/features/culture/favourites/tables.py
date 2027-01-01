from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.features.culture.constants import (
    FAVOURITE_KINDS, FAVOURITE_RATINGS, FAVOURITE_SOURCES, FAVOURITE_STATES, in_clause,
)


class Favourite(Base):
    """Something the user likes (or avoids). Removing one keeps the row, so an import never brings it back."""

    __tablename__ = "favourites"
    __table_args__ = (
        UniqueConstraint("kind", "normalized_name", name="uq_culture_favourites_kind_name"),
        CheckConstraint(in_clause("kind", FAVOURITE_KINDS), name="ck_culture_favourites_kind"),
        CheckConstraint(in_clause("rating", FAVOURITE_RATINGS), name="ck_culture_favourites_rating"),
        CheckConstraint(in_clause("state", FAVOURITE_STATES), name="ck_culture_favourites_state"),
        CheckConstraint(in_clause("source", FAVOURITE_SOURCES), name="ck_culture_favourites_source"),
        {"schema": "culture"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # The event categories it applies to; NULL = any.
    categories: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String(10)), nullable=True)
    rating: Mapped[str] = mapped_column(String(5), nullable=False, server_default="like")
    state: Mapped[str] = mapped_column(String(10), nullable=False, server_default="confirmed")
    # Children's or family taste: used for family events only.
    family: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    source: Mapped[str] = mapped_column(String(10), nullable=False, server_default="manual")
    external_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    score: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
