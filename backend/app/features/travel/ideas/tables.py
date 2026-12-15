from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Table, Text, func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.features.location.cities.tables import City
from app.features.travel.constants import (
    IDEA_SEASONS, IDEA_SOURCES, IDEA_STATUSES, IDEA_STRATEGIES, PRICE_SOURCES, in_clause,
)
from app.features.travel.tags.tables import TravelTag

# The candidate destinations of an idea: one city for "Seville weekend", several for "somewhere warm in March".
trip_ideas_cities = Table(
    "trip_ideas_cities",
    Base.metadata,
    Column("idea_id", ForeignKey("travel.trip_ideas.id", ondelete="CASCADE"), primary_key=True),
    Column("city_id", ForeignKey("location.cities.id", ondelete="CASCADE"), primary_key=True, index=True),
    schema="travel",
)

# The trip tag vocabulary (family, ski, ...), shared with trips and places.
trip_ideas_tags = Table(
    "trip_ideas_tags",
    Base.metadata,
    Column("idea_id", ForeignKey("travel.trip_ideas.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("travel.tags.id", ondelete="CASCADE"), primary_key=True, index=True),
    schema="travel",
)


class TripIdea(Base):
    """A trip not yet booked. Kept apart from `travel.trips` so no consumer of trips (warnings, insights, finance tags,
    reminders, map) ever sees an idea; booking one prefills a real trip and records its id here."""

    __tablename__ = "trip_ideas"
    __table_args__ = (
        CheckConstraint(in_clause("status", IDEA_STATUSES), name="ck_travel_trip_ideas_status"),
        CheckConstraint(in_clause("strategy", IDEA_STRATEGIES), name="ck_travel_trip_ideas_strategy"),
        CheckConstraint(in_clause("source", IDEA_SOURCES), name="ck_travel_trip_ideas_source"),
        CheckConstraint("season IS NULL OR " + in_clause("season", IDEA_SEASONS), name="ck_travel_trip_ideas_season"),
        CheckConstraint("(window_start IS NULL) = (window_end IS NULL)", name="ck_travel_trip_ideas_window_pair"),
        CheckConstraint("window_end IS NULL OR window_end >= window_start", name="ck_travel_trip_ideas_window"),
        CheckConstraint("nights_min IS NULL OR nights_min >= 1", name="ck_travel_trip_ideas_nights_min"),
        CheckConstraint(
            "nights_max IS NULL OR nights_max >= COALESCE(nights_min, 1)", name="ck_travel_trip_ideas_nights_max"
        ),
        CheckConstraint(
            "target_discount_pct IS NULL OR target_discount_pct BETWEEN 1 AND 90", name="ck_travel_trip_ideas_discount"
        ),
        CheckConstraint("max_flight_hours IS NULL OR max_flight_hours BETWEEN 0 AND 30", name="ck_travel_trip_ideas_hours"),
        {"schema": "travel"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="idea")
    dropped_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # An area rather than a city ("Alps", "Canaries"); cities are in `cities`.
    region: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    window_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    window_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    nights_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    nights_max: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    season: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    strategy: Mapped[str] = mapped_column(String(16), nullable=False, server_default="plan")
    target_price_eur: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    target_discount_pct: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    travelers: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    budget_eur: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    estimated_cost_eur: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    estimate_breakdown: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # The day the estimate's prices were seen: estimates go stale.
    estimated_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False, server_default="advisor")
    trip_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("travel.trips.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Overrides of the travel profile's defaults; NULL = use the profile's value.
    airports: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    max_flight_hours: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    direct_only: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    likes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    dislikes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    profile_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    cities: Mapped[List[City]] = relationship(City, secondary=trip_ideas_cities, lazy="selectin", order_by=City.name)
    tags: Mapped[List[TravelTag]] = relationship(
        TravelTag, secondary=trip_ideas_tags, lazy="selectin", order_by=TravelTag.name
    )
    prices: Mapped[List["TripIdeaPrice"]] = relationship(
        "TripIdeaPrice", lazy="selectin", order_by="(TripIdeaPrice.observed_on, TripIdeaPrice.id)",
        cascade="all, delete-orphan", passive_deletes=True,
    )


class TripIdeaPrice(Base):
    """One price seen for an idea: a flight-only alert, a stay quote or a whole-trip price, each part optional."""

    __tablename__ = "trip_idea_prices"
    __table_args__ = (
        CheckConstraint(in_clause("source", PRICE_SOURCES), name="ck_travel_trip_idea_prices_source"),
        CheckConstraint(
            "return_date IS NULL OR depart_date IS NULL OR return_date >= depart_date", name="ck_travel_trip_idea_prices_dates"
        ),
        CheckConstraint(
            "num_nonnulls(flights_eur, stay_eur, other_eur) >= 1", name="ck_travel_trip_idea_prices_a_part"
        ),
        CheckConstraint(
            "COALESCE(flights_eur, 0) >= 0 AND COALESCE(stay_eur, 0) >= 0 AND COALESCE(other_eur, 0) >= 0",
            name="ck_travel_trip_idea_prices_not_negative",
        ),
        {"schema": "travel"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    idea_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("travel.trip_ideas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    observed_on: Mapped[date] = mapped_column(Date, nullable=False)
    depart_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    return_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    city_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("location.cities.id", ondelete="SET NULL"), nullable=True
    )
    flights_eur: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    stay_eur: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    other_eur: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    # The sum of the parts, set on write.
    total_eur: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
