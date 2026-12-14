"""Richer trip weather: feels-like, rain probability, wind, daylight

Upgrade: nullable columns on `travel.trip_weather`: feels-like min and max, the day's highest rain probability and
three day-parts of it (06-12, 12-18 and 18-23 local), the top wind speed, and sunrise and sunset (local times).
Rows already saved keep nulls until their next refresh; climate and actual rows never get probabilities.

Downgrade: drops the columns.

Revision ID: 112
Revises: 111
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op

revision = "112"
down_revision = "111"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("feels_min_c", sa.Float()),
    ("feels_max_c", sa.Float()),
    ("precip_prob_max", sa.Integer()),
    ("precip_prob_am", sa.Integer()),
    ("precip_prob_pm", sa.Integer()),
    ("precip_prob_eve", sa.Integer()),
    ("wind_max_kmh", sa.Float()),
    ("sunrise", sa.Time()),
    ("sunset", sa.Time()),
)


def upgrade() -> None:
    for name, type_ in _COLUMNS:
        op.add_column("trip_weather", sa.Column(name, type_, nullable=True), schema="travel")


def downgrade() -> None:
    for name, _ in reversed(_COLUMNS):
        op.drop_column("trip_weather", name, schema="travel")
