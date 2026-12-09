"""Study practice items: kinds, cadence, FSRS, practice logs, track shares, units, skills, review notes

Upgrade: `study.tracks` gains `weekly_minutes` (share of the weekly budget), `review_every_days`, `level_scale` and
`paused_until`. `study.plan_items` becomes a practice item (kind one_shot / drill / maintenance, minutes per session,
cadence, optional objective and target, FSRS state, due date, snooze, retirement) and loses `is_done`: every existing
item becomes a one-shot of 10 minutes, and each done one gets a practice log at its last update. New tables:
`study.practice_logs`, `study.plan_units` (paths, used by a later phase), `study.track_skills`, `study.review_notes`.
The `study.max_active_plans` setting is removed (the weekly minutes budget replaces the plan count cap).

Downgrade: restores `is_done` from the logs of one-shot items, drops the new tables and columns, and restores the
setting with its old default.

Revision ID: 106
Revises: 105
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "106"
down_revision = "105"
branch_labels = None
depends_on = None

_OLD_SOURCE_TYPES = "('cs_tag', 'interview_stage', 'interview_process', 'story_gap', 'manual')"
_NEW_SOURCE_TYPES = (
    "('cs_tag', 'interview_stage', 'interview_process', 'story_gap', 'music_item', 'language_tag', 'teacher', 'manual')"
)


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def upgrade() -> None:
    op.add_column("tracks", sa.Column("weekly_minutes", sa.Integer(), nullable=True), schema="study")
    op.add_column(
        "tracks",
        sa.Column("review_every_days", sa.Integer(), nullable=False, server_default="7"),
        schema="study",
    )
    op.add_column("tracks", sa.Column("level_scale", sa.String(10), nullable=True), schema="study")
    op.add_column("tracks", sa.Column("paused_until", sa.Date(), nullable=True), schema="study")
    op.create_check_constraint(
        "ck_study_tracks_level_scale", "tracks", "level_scale IN ('cefr', 'grade', 'rating')", schema="study"
    )

    op.create_table(
        "track_skills",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("level", sa.String(10), nullable=False),
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["track_id"], ["study.tracks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("track_id", "name", name="uq_study_track_skills_track_name"),
        schema="study",
    )
    op.create_index("ix_study_track_skills_id", "track_skills", ["id"], schema="study")

    op.create_table(
        "review_notes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("track_id", sa.Integer(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["track_id"], ["study.tracks.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        schema="study",
    )
    op.create_index("ix_study_review_notes_id", "review_notes", ["id"], schema="study")
    op.create_index("ix_study_review_notes_track_id", "review_notes", ["track_id", "reviewed_at"], schema="study")

    op.create_table(
        "plan_units",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("concept", sa.Text(), nullable=True),
        sa.Column("material", sa.Text(), nullable=True),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="locked"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["plan_id"], ["study.plans.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("status IN ('locked', 'current', 'done')", name="ck_study_plan_units_status"),
        schema="study",
    )
    op.create_index("ix_study_plan_units_id", "plan_units", ["id"], schema="study")
    op.create_index("ix_study_plan_units_plan_position", "plan_units", ["plan_id", "position"], schema="study")
    op.create_index(
        "uq_study_plan_units_one_current",
        "plan_units",
        ["plan_id"],
        unique=True,
        schema="study",
        postgresql_where=sa.text("status = 'current'"),
    )

    # plan_items -> practice items
    op.add_column("plan_items", sa.Column("unit_id", sa.Integer(), nullable=True), schema="study")
    op.create_foreign_key(
        "fk_study_plan_items_unit_id", "plan_items", "plan_units", ["unit_id"], ["id"],
        source_schema="study", referent_schema="study", ondelete="RESTRICT",
    )
    op.add_column("plan_items", sa.Column("role", sa.String(12), nullable=True), schema="study")
    op.add_column(
        "plan_items", sa.Column("kind", sa.String(12), nullable=False, server_default="one_shot"), schema="study"
    )
    op.add_column("plan_items", sa.Column("material", sa.Text(), nullable=True), schema="study")
    op.add_column(
        "plan_items", sa.Column("minutes", sa.SmallInteger(), nullable=False, server_default="10"), schema="study"
    )
    op.add_column("plan_items", sa.Column("cadence_rule", sa.String(255), nullable=True), schema="study")
    op.add_column("plan_items", sa.Column("objective", sa.Text(), nullable=True), schema="study")
    op.add_column("plan_items", sa.Column("target", sa.Numeric(), nullable=True), schema="study")
    op.add_column("plan_items", sa.Column("target_unit", sa.String(20), nullable=True), schema="study")
    op.add_column("plan_items", sa.Column("comparator", sa.String(2), nullable=True), schema="study")
    op.add_column(
        "plan_items", sa.Column("objective_reached_at", sa.DateTime(timezone=True), nullable=True), schema="study"
    )
    op.add_column("plan_items", sa.Column("fsrs_state", sa.String(12), nullable=True), schema="study")
    op.add_column("plan_items", sa.Column("stability", sa.Float(), nullable=True), schema="study")
    op.add_column("plan_items", sa.Column("difficulty", sa.Float(), nullable=True), schema="study")
    op.add_column("plan_items", sa.Column("due_at", sa.DateTime(timezone=True), nullable=True), schema="study")
    op.add_column(
        "plan_items", sa.Column("last_review_at", sa.DateTime(timezone=True), nullable=True), schema="study"
    )
    op.add_column(
        "plan_items", sa.Column("repetitions", sa.Integer(), nullable=False, server_default="0"), schema="study"
    )
    op.add_column("plan_items", sa.Column("lapses", sa.Integer(), nullable=False, server_default="0"), schema="study")
    op.add_column("plan_items", sa.Column("snoozed_until", sa.Date(), nullable=True), schema="study")
    op.add_column("plan_items", sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True), schema="study")
    op.create_index("ix_study_plan_items_due_at", "plan_items", ["due_at"], schema="study")
    op.create_index("ix_study_plan_items_unit_id", "plan_items", ["unit_id"], schema="study")

    op.drop_constraint("ck_study_plan_items_source_type", "plan_items", schema="study", type_="check")
    op.create_check_constraint(
        "ck_study_plan_items_source_type", "plan_items", f"source_type IN {_NEW_SOURCE_TYPES}", schema="study"
    )
    op.create_check_constraint(
        "ck_study_plan_items_kind", "plan_items", "kind IN ('one_shot', 'drill', 'maintenance')", schema="study"
    )
    op.create_check_constraint(
        "ck_study_plan_items_role", "plan_items", "role IN ('warmup', 'exercise', 'application')", schema="study"
    )
    op.create_check_constraint(
        "ck_study_plan_items_drill_cadence", "plan_items", "kind <> 'drill' OR cadence_rule IS NOT NULL",
        schema="study",
    )
    op.create_check_constraint(
        "ck_study_plan_items_comparator", "plan_items", "comparator IN ('>=', '<=')", schema="study"
    )
    op.create_check_constraint(
        "ck_study_plan_items_fsrs_state",
        "plan_items",
        "fsrs_state IN ('new', 'learning', 'review', 'relearning')",
        schema="study",
    )
    op.create_check_constraint("ck_study_plan_items_minutes", "plan_items", "minutes > 0", schema="study")

    op.create_table(
        "practice_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutes", sa.SmallInteger(), nullable=True),
        sa.Column("value", sa.Numeric(), nullable=True),
        sa.Column("rating", sa.SmallInteger(), nullable=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(["item_id"], ["study.plan_items.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 4", name="ck_study_practice_logs_rating"),
        sa.CheckConstraint(
            "source IN ('telegram', 'portal', 'session', 'mcp', 'sync', 'grader')",
            name="ck_study_practice_logs_source",
        ),
        schema="study",
    )
    op.create_index("ix_study_practice_logs_id", "practice_logs", ["id"], schema="study")
    op.create_index("ix_study_practice_logs_item_done", "practice_logs", ["item_id", "done_at"], schema="study")
    op.create_index("ix_study_practice_logs_done_at", "practice_logs", ["done_at"], schema="study")

    op.execute(
        "INSERT INTO study.practice_logs (item_id, done_at, source) "
        "SELECT id, updated_at, 'mcp' FROM study.plan_items WHERE is_done"
    )
    op.drop_column("plan_items", "is_done", schema="study")
    op.execute("DELETE FROM core.settings WHERE key = 'study.max_active_plans'")


def downgrade() -> None:
    op.add_column(
        "plan_items", sa.Column("is_done", sa.Boolean(), nullable=False, server_default=sa.false()), schema="study"
    )
    op.execute(
        "UPDATE study.plan_items SET is_done = TRUE "
        "WHERE EXISTS (SELECT 1 FROM study.practice_logs l WHERE l.item_id = plan_items.id)"
    )
    op.drop_table("practice_logs", schema="study")

    for name in (
        "ck_study_plan_items_minutes", "ck_study_plan_items_fsrs_state", "ck_study_plan_items_comparator",
        "ck_study_plan_items_drill_cadence", "ck_study_plan_items_role", "ck_study_plan_items_kind",
    ):
        op.drop_constraint(name, "plan_items", schema="study", type_="check")
    # Items from the new source types cannot satisfy the old check.
    op.execute("UPDATE study.plan_items SET source_type = 'manual' WHERE source_type NOT IN " + _OLD_SOURCE_TYPES)
    op.drop_constraint("ck_study_plan_items_source_type", "plan_items", schema="study", type_="check")
    op.create_check_constraint(
        "ck_study_plan_items_source_type", "plan_items", f"source_type IN {_OLD_SOURCE_TYPES}", schema="study"
    )
    op.drop_index("ix_study_plan_items_unit_id", table_name="plan_items", schema="study")
    op.drop_index("ix_study_plan_items_due_at", table_name="plan_items", schema="study")
    op.drop_constraint("fk_study_plan_items_unit_id", "plan_items", schema="study", type_="foreignkey")
    for column in (
        "retired_at", "snoozed_until", "lapses", "repetitions", "last_review_at", "due_at", "difficulty",
        "stability", "fsrs_state", "objective_reached_at", "comparator", "target_unit", "target", "objective",
        "cadence_rule", "minutes", "material", "kind", "role", "unit_id",
    ):
        op.drop_column("plan_items", column, schema="study")

    op.drop_table("plan_units", schema="study")
    op.drop_table("review_notes", schema="study")
    op.drop_table("track_skills", schema="study")

    op.drop_constraint("ck_study_tracks_level_scale", "tracks", schema="study", type_="check")
    for column in ("paused_until", "level_scale", "review_every_days", "weekly_minutes"):
        op.drop_column("tracks", column, schema="study")
    op.execute(
        "INSERT INTO core.settings (key, value) VALUES ('study.max_active_plans', '3') ON CONFLICT (key) DO NOTHING"
    )
