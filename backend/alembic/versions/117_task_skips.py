"""How each cycle of a recurring task was closed: done or skipped

Revision ID: 117
Revises: 116
Create Date: 2026-12-30
"""
import sqlalchemy as sa
from alembic import op

revision = "117"
down_revision = "116"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "task_completions",
        sa.Column("status", sa.String(16), server_default="DONE", nullable=False),
        schema="organizer",
    )
    op.create_check_constraint(
        "ck_task_completions_status", "task_completions", "status IN ('DONE', 'SKIPPED')", schema="organizer"
    )


def downgrade() -> None:
    # A skip would read as done without the column, so it goes too.
    op.execute("DELETE FROM organizer.task_completions WHERE status = 'SKIPPED'")
    op.drop_constraint("ck_task_completions_status", "task_completions", schema="organizer", type_="check")
    op.drop_column("task_completions", "status", schema="organizer")
