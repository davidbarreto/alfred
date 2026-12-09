"""Study item score files

Upgrade: `study.plan_items.score_file`, the path (under MEDIA_STORAGE_DIR, `study/scores/<item_id>.<ext>`) of an
uploaded Guitar Pro, MusicXML or alphaTex score.

Downgrade: drops the column (the files stay on disk).

Revision ID: 107
Revises: 106
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "107"
down_revision = "106"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plan_items", sa.Column("score_file", sa.String(255), nullable=True), schema="study")


def downgrade() -> None:
    op.drop_column("plan_items", "score_file", schema="study")
