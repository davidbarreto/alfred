"""Topic on memories

Upgrade: nullable `topic` on `core.memories` (the area a fact belongs to: home, finance, ...), with an index.

Downgrade: drops the index and the column.

Revision ID: 109
Revises: 108
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op

revision = "109"
down_revision = "108"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("memories", sa.Column("topic", sa.String(50), nullable=True), schema="core")
    op.create_index("ix_core_memories_topic", "memories", ["topic"], schema="core")


def downgrade() -> None:
    op.drop_index("ix_core_memories_topic", table_name="memories", schema="core")
    op.drop_column("memories", "topic", schema="core")
