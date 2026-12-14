"""Finance health snapshots (financial advisor: health score, warnings and tips)

Upgrade: `finance.health_snapshots`, one stored checkup (score, components, metrics, warnings, tips, notes).

Downgrade: drops the table.

Revision ID: 113
Revises: 112
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "113"
down_revision = "112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "health_snapshots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("taken_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.Column("period_from", sa.Date, nullable=False),
        sa.Column("period_to", sa.Date, nullable=False),
        sa.Column("score", sa.Integer, nullable=True),
        sa.Column("confidence", sa.String(10), nullable=False),
        sa.Column("components", JSONB, nullable=False),
        sa.Column("metrics", JSONB, nullable=False),
        sa.Column("warnings", JSONB, nullable=False),
        sa.Column("tips", JSONB, nullable=False),
        sa.Column("notes", sa.Text, nullable=True),
        schema="finance",
    )


def downgrade() -> None:
    op.drop_table("health_snapshots", schema="finance")
