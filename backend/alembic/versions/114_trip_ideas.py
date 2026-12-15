"""Trip ideas: trips not yet booked, the prices seen for them and a link owner

Upgrade: `travel.trip_ideas` (title, status, window or season, nights, strategy and targets, travellers, budget, estimate,
nullable overrides of the travel profile, the trip it became), `trip_ideas_cities` and `trip_ideas_tags` association
tables, `travel.trip_idea_prices` (one price seen, parts optional, `total_eur` set on write) and an `idea_id` owner on
`travel.links` (the one-parent check now counts it).

Downgrade: removes the owner (deleting links that belong to ideas), the tables and their rows.

Revision ID: 114
Revises: 113
Create Date: 2026-12-15
"""
import sqlalchemy as sa
from alembic import op

revision = "114"
down_revision = "113"
branch_labels = None
depends_on = None

_STATUSES = ("idea", "shortlisted", "booked", "dropped")
_STRATEGIES = ("plan", "price_target", "budget_first", "below_normal")
_SOURCES = ("advisor", "user")
_SEASONS = ("winter", "spring", "summer", "autumn")
_PRICE_SOURCES = ("google_flights_alert", "booking", "web", "user", "travelpayouts")


def _in(column: str, values: tuple[str, ...]) -> str:
    return "{} IN ({})".format(column, ", ".join(f"'{v}'" for v in values))


def upgrade() -> None:
    op.create_table(
        "trip_ideas",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="idea"),
        sa.Column("dropped_reason", sa.Text(), nullable=True),
        sa.Column("region", sa.String(100), nullable=True),
        sa.Column("window_start", sa.Date(), nullable=True),
        sa.Column("window_end", sa.Date(), nullable=True),
        sa.Column("nights_min", sa.Integer(), nullable=True),
        sa.Column("nights_max", sa.Integer(), nullable=True),
        sa.Column("season", sa.String(10), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("strategy", sa.String(16), nullable=False, server_default="plan"),
        sa.Column("target_price_eur", sa.Numeric(10, 2), nullable=True),
        sa.Column("target_discount_pct", sa.Integer(), nullable=True),
        sa.Column("travelers", sa.Text(), nullable=True),
        sa.Column("budget_eur", sa.Numeric(10, 2), nullable=True),
        sa.Column("estimated_cost_eur", sa.Numeric(10, 2), nullable=True),
        sa.Column("estimate_breakdown", sa.Text(), nullable=True),
        sa.Column("estimated_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("source", sa.String(10), nullable=False, server_default="advisor"),
        sa.Column("trip_id", sa.Integer(), sa.ForeignKey("travel.trips.id", ondelete="SET NULL"), nullable=True),
        sa.Column("airports", sa.String(100), nullable=True),
        sa.Column("max_flight_hours", sa.Integer(), nullable=True),
        sa.Column("direct_only", sa.Boolean(), nullable=True),
        sa.Column("likes", sa.Text(), nullable=True),
        sa.Column("dislikes", sa.Text(), nullable=True),
        sa.Column("profile_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(_in("status", _STATUSES), name="ck_travel_trip_ideas_status"),
        sa.CheckConstraint(_in("strategy", _STRATEGIES), name="ck_travel_trip_ideas_strategy"),
        sa.CheckConstraint(_in("source", _SOURCES), name="ck_travel_trip_ideas_source"),
        sa.CheckConstraint("season IS NULL OR " + _in("season", _SEASONS), name="ck_travel_trip_ideas_season"),
        sa.CheckConstraint("(window_start IS NULL) = (window_end IS NULL)", name="ck_travel_trip_ideas_window_pair"),
        sa.CheckConstraint("window_end IS NULL OR window_end >= window_start", name="ck_travel_trip_ideas_window"),
        sa.CheckConstraint("nights_min IS NULL OR nights_min >= 1", name="ck_travel_trip_ideas_nights_min"),
        sa.CheckConstraint(
            "nights_max IS NULL OR nights_max >= COALESCE(nights_min, 1)", name="ck_travel_trip_ideas_nights_max"
        ),
        sa.CheckConstraint(
            "target_discount_pct IS NULL OR target_discount_pct BETWEEN 1 AND 90", name="ck_travel_trip_ideas_discount"
        ),
        sa.CheckConstraint("max_flight_hours IS NULL OR max_flight_hours BETWEEN 0 AND 30", name="ck_travel_trip_ideas_hours"),
        schema="travel",
    )
    op.create_index("ix_travel_trip_ideas_id", "trip_ideas", ["id"], schema="travel")
    op.create_index("ix_travel_trip_ideas_trip_id", "trip_ideas", ["trip_id"], schema="travel")

    op.create_table(
        "trip_ideas_cities",
        sa.Column("idea_id", sa.Integer(), sa.ForeignKey("travel.trip_ideas.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("city_id", sa.Integer(), sa.ForeignKey("location.cities.id", ondelete="CASCADE"), primary_key=True),
        schema="travel",
    )
    op.create_index("ix_travel_trip_ideas_cities_city_id", "trip_ideas_cities", ["city_id"], schema="travel")
    op.create_table(
        "trip_ideas_tags",
        sa.Column("idea_id", sa.Integer(), sa.ForeignKey("travel.trip_ideas.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_id", sa.Integer(), sa.ForeignKey("travel.tags.id", ondelete="CASCADE"), primary_key=True),
        schema="travel",
    )
    op.create_index("ix_travel_trip_ideas_tags_tag_id", "trip_ideas_tags", ["tag_id"], schema="travel")

    op.create_table(
        "trip_idea_prices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("idea_id", sa.Integer(), sa.ForeignKey("travel.trip_ideas.id", ondelete="CASCADE"), nullable=False),
        sa.Column("observed_on", sa.Date(), nullable=False),
        sa.Column("depart_date", sa.Date(), nullable=True),
        sa.Column("return_date", sa.Date(), nullable=True),
        sa.Column("city_id", sa.Integer(), sa.ForeignKey("location.cities.id", ondelete="SET NULL"), nullable=True),
        sa.Column("flights_eur", sa.Numeric(10, 2), nullable=True),
        sa.Column("stay_eur", sa.Numeric(10, 2), nullable=True),
        sa.Column("other_eur", sa.Numeric(10, 2), nullable=True),
        sa.Column("total_eur", sa.Numeric(10, 2), nullable=False),
        sa.Column("source", sa.String(24), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(_in("source", _PRICE_SOURCES), name="ck_travel_trip_idea_prices_source"),
        sa.CheckConstraint(
            "return_date IS NULL OR depart_date IS NULL OR return_date >= depart_date", name="ck_travel_trip_idea_prices_dates"
        ),
        sa.CheckConstraint("num_nonnulls(flights_eur, stay_eur, other_eur) >= 1", name="ck_travel_trip_idea_prices_a_part"),
        sa.CheckConstraint(
            "COALESCE(flights_eur, 0) >= 0 AND COALESCE(stay_eur, 0) >= 0 AND COALESCE(other_eur, 0) >= 0",
            name="ck_travel_trip_idea_prices_not_negative",
        ),
        schema="travel",
    )
    op.create_index("ix_travel_trip_idea_prices_id", "trip_idea_prices", ["id"], schema="travel")
    op.create_index("ix_travel_trip_idea_prices_idea_id", "trip_idea_prices", ["idea_id"], schema="travel")

    op.add_column(
        "links",
        sa.Column("idea_id", sa.Integer(), sa.ForeignKey("travel.trip_ideas.id", ondelete="CASCADE"), nullable=True),
        schema="travel",
    )
    op.create_index("ix_travel_links_idea_id", "links", ["idea_id"], schema="travel")
    op.create_unique_constraint("uq_travel_links_idea_url", "links", ["idea_id", "url"], schema="travel")
    op.drop_constraint("ck_travel_links_one_parent", "links", schema="travel", type_="check")
    op.create_check_constraint(
        "ck_travel_links_one_parent", "links", "num_nonnulls(trip_id, place_id, city_id, country_id, idea_id) = 1", schema="travel"
    )


def downgrade() -> None:
    op.drop_constraint("ck_travel_links_one_parent", "links", schema="travel", type_="check")
    op.execute("DELETE FROM travel.links WHERE idea_id IS NOT NULL")
    op.create_check_constraint(
        "ck_travel_links_one_parent", "links", "num_nonnulls(trip_id, place_id, city_id, country_id) = 1", schema="travel"
    )
    op.drop_constraint("uq_travel_links_idea_url", "links", schema="travel", type_="unique")
    op.drop_index("ix_travel_links_idea_id", table_name="links", schema="travel")
    op.drop_column("links", "idea_id", schema="travel")
    op.drop_table("trip_idea_prices", schema="travel")
    op.drop_table("trip_ideas_tags", schema="travel")
    op.drop_table("trip_ideas_cities", schema="travel")
    op.drop_table("trip_ideas", schema="travel")
