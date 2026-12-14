from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.features.travel.constants import TRAVELER_NEEDS


class TripTraveler(Base):
    """One person on a trip. The label is free text ("child", "grandmother"), never required to be a name."""
    __tablename__ = "trip_travelers"
    __table_args__ = (
        CheckConstraint("age IS NULL OR age BETWEEN 0 AND 120", name="ck_travel_trip_travelers_age"),
        CheckConstraint("birth_year IS NULL OR birth_year BETWEEN 1900 AND 2100", name="ck_travel_trip_travelers_birth_year"),
        CheckConstraint("age IS NULL OR birth_year IS NULL", name="ck_travel_trip_travelers_age_or_birth_year"),
        CheckConstraint(
            "needs <@ ARRAY[{}]::varchar[]".format(", ".join(f"'{n}'" for n in TRAVELER_NEEDS)),
            name="ck_travel_trip_travelers_needs",
        ),
        Index("ix_travel_trip_travelers_trip_id", "trip_id"),
        {"schema": "travel"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("travel.trips.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    # Age on the trip, or the year of birth (then the age is worked out on the trip's start date); never both.
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    birth_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    needs: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
