"""Who travels on a trip

Upgrade: `travel.trip_travelers`, one row per person on a trip: a free `label` (never required to be a name), an `age`
or a `birth_year` (at most one, both nullable) and `needs`, a subset of a fixed set. Deleting a trip deletes its
travellers. `trips.travelers` (free text) stays as it is.

Downgrade: drops the table.

Revision ID: 111
Revises: 110
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "111"
down_revision = "110"
branch_labels = None
depends_on = None

_NEEDS = ("wheelchair", "stroller", "limited_walking", "no_stairs", "heat_sensitive", "no_heights")


def upgrade() -> None:
    allowed = ", ".join(f"'{n}'" for n in _NEEDS)
    op.create_table(
        "trip_travelers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trip_id", sa.Integer(), sa.ForeignKey("travel.trips.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("age", sa.Integer(), nullable=True),
        sa.Column("birth_year", sa.Integer(), nullable=True),
        sa.Column("needs", ARRAY(sa.String()), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("age IS NULL OR age BETWEEN 0 AND 120", name="ck_travel_trip_travelers_age"),
        sa.CheckConstraint(
            "birth_year IS NULL OR birth_year BETWEEN 1900 AND 2100", name="ck_travel_trip_travelers_birth_year"
        ),
        sa.CheckConstraint("age IS NULL OR birth_year IS NULL", name="ck_travel_trip_travelers_age_or_birth_year"),
        sa.CheckConstraint(f"needs <@ ARRAY[{allowed}]::varchar[]", name="ck_travel_trip_travelers_needs"),
        schema="travel",
    )
    op.create_index("ix_travel_trip_travelers_trip_id", "trip_travelers", ["trip_id"], schema="travel")


def downgrade() -> None:
    op.drop_index("ix_travel_trip_travelers_trip_id", table_name="trip_travelers", schema="travel")
    op.drop_table("trip_travelers", schema="travel")
