"""Culture events (events advisor, phase 2)

Upgrade: creates `culture.events` (shows found or booked) and `culture.events_performers`. A booked event points
at its travel visit; title + city + first day is unique so nothing is suggested twice. The app user's default
privileges on the schema (migration 119) cover the new tables.

Downgrade: drops both tables.

Revision ID: 120
Revises: 119
Create Date: 2027-01-01
"""
import sqlalchemy as sa
from alembic import op

revision = "120"
down_revision = "119"
branch_labels = None
depends_on = None

_SCHEMA = "culture"
_CATEGORIES = ("concert", "orchestra", "opera", "musical", "theatre", "cinema")
_STATUSES = ("new", "interested", "booked", "dismissed")
_SOURCES = ("manual", "scout")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("category", sa.String(10), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("normalized_title", sa.String(200), nullable=False),
        sa.Column("city_id", sa.Integer, sa.ForeignKey("location.cities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("venue_place_id", sa.Integer, sa.ForeignKey("location.places.id", ondelete="SET NULL")),
        sa.Column("venue_name", sa.String(200)),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("start_time", sa.Time),
        sa.Column("ends_on", sa.Date),
        sa.Column("on_sale_at", sa.DateTime(timezone=True)),
        sa.Column("book_by", sa.Date),
        sa.Column("price_eur", sa.Numeric(10, 2)),
        sa.Column("price_seen_on", sa.Date),
        sa.Column("url", sa.Text),
        sa.Column("source", sa.String(10), nullable=False, server_default="manual"),
        sa.Column("reason", sa.Text),
        sa.Column("status", sa.String(10), nullable=False, server_default="new"),
        sa.Column("dismissed_reason", sa.Text),
        sa.Column("show_grade", sa.Integer),
        sa.Column("visit_id", sa.Integer, sa.ForeignKey("travel.visits.id", ondelete="SET NULL"), unique=True),
        sa.Column("activity_log_id", sa.Integer, sa.ForeignKey("organizer.activity_logs.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("normalized_title", "city_id", "starts_on", name="uq_culture_events_title_city_day"),
        sa.CheckConstraint(_in("category", _CATEGORIES), name="ck_culture_events_category"),
        sa.CheckConstraint(_in("status", _STATUSES), name="ck_culture_events_status"),
        sa.CheckConstraint(_in("source", _SOURCES), name="ck_culture_events_source"),
        sa.CheckConstraint("ends_on IS NULL OR ends_on >= starts_on", name="ck_culture_events_dates"),
        sa.CheckConstraint("show_grade IS NULL OR show_grade BETWEEN 1 AND 5", name="ck_culture_events_show_grade"),
        schema=_SCHEMA,
    )
    op.create_index("ix_culture_events_status_starts_on", "events", ["status", "starts_on"], schema=_SCHEMA)
    op.create_table(
        "events_performers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("culture.events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("favourite_id", sa.Integer, sa.ForeignKey("culture.favourites.id", ondelete="SET NULL")),
        sa.UniqueConstraint("event_id", "name", name="uq_culture_events_performers_name"),
        schema=_SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("events_performers", schema=_SCHEMA)
    op.drop_index("ix_culture_events_status_starts_on", table_name="events", schema=_SCHEMA)
    op.drop_table("events", schema=_SCHEMA)
