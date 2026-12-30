"""Time of day on finance transactions

Revision ID: 115
Revises: 114
"""
import sqlalchemy as sa
from alembic import op

revision = "115"
down_revision = "114"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("occurred_time", sa.Time(), nullable=True), schema="finance")


def downgrade() -> None:
    op.drop_column("transactions", "occurred_time", schema="finance")
