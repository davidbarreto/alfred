from datetime import date, datetime, time
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, Time, UniqueConstraint, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import LocalDateTime
from app.features.culture.constants import EVENT_CATEGORIES, EVENT_SOURCES, EVENT_STATUSES, in_clause
from app.features.culture.favourites.tables import Favourite  # noqa: F401 - FK target
from app.features.location.cities.tables import City
from app.features.location.places.tables import Place
from app.features.organizer.activities.tables import ActivityLog  # noqa: F401 - FK target
from app.features.travel.visits.tables import Visit


class Event(Base):
    """A show found or booked. Whether it was attended is read from its visit, never stored."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("normalized_title", "city_id", "starts_on", name="uq_culture_events_title_city_day"),
        CheckConstraint(in_clause("category", EVENT_CATEGORIES), name="ck_culture_events_category"),
        CheckConstraint(in_clause("status", EVENT_STATUSES), name="ck_culture_events_status"),
        CheckConstraint(in_clause("source", EVENT_SOURCES), name="ck_culture_events_source"),
        CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="ck_culture_events_dates"),
        CheckConstraint("show_grade IS NULL OR show_grade BETWEEN 1 AND 5", name="ck_culture_events_show_grade"),
        Index("ix_culture_events_status_starts_on", "status", "starts_on"),
        {"schema": "culture"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(10), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_title: Mapped[str] = mapped_column(String(200), nullable=False)
    city_id: Mapped[int] = mapped_column(ForeignKey("location.cities.id", ondelete="RESTRICT"), nullable=False)
    venue_place_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("location.places.id", ondelete="SET NULL"), nullable=True
    )
    venue_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[Optional[time]] = mapped_column(Time, nullable=True)
    # The last day of a run or festival.
    ends_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    on_sale_at: Mapped[Optional[datetime]] = mapped_column(LocalDateTime, nullable=True)
    book_by: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    price_eur: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    price_seen_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False, server_default="manual")
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="new")
    dismissed_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    show_grade: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    visit_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("travel.visits.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    activity_log_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("organizer.activity_logs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    city: Mapped[City] = relationship(City, lazy="joined")
    venue_place: Mapped[Optional[Place]] = relationship(Place, lazy="joined")
    visit: Mapped[Optional[Visit]] = relationship(Visit, lazy="joined")
    performers: Mapped[List["EventPerformer"]] = relationship(
        "EventPerformer", cascade="all, delete-orphan", lazy="selectin", order_by="EventPerformer.id"
    )


class EventPerformer(Base):
    __tablename__ = "events_performers"
    __table_args__ = (
        UniqueConstraint("event_id", "name", name="uq_culture_events_performers_name"),
        {"schema": "culture"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("culture.events.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    favourite_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("culture.favourites.id", ondelete="SET NULL"), nullable=True
    )
