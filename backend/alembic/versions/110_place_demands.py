"""What a place demands of the people who go there

Upgrade: nullable `min_age`, `min_height_cm`, `step_free`, `stroller_ok`, `effort`, `exposure` and `visit_minutes` on
`location.places` (null = unknown, never assumed), with CHECK constraints on the ranges and the two fixed sets. Fills
them from the place tags the trip itinerary advisor used until now (`18+`, `min-age-N`, `min-height-N`, `step-free`,
`stairs`, `stroller-ok`, `no-stroller`, `long-walk`, `indoor`, `outdoor`, `covered`), only where the column is still
null. The tags stay.

Downgrade: drops the constraints and the columns (the tags are still there).

Revision ID: 110
Revises: 109
Create Date: 2026-12-14
"""
import sqlalchemy as sa
from alembic import op

revision = "110"
down_revision = "109"
branch_labels = None
depends_on = None

_TAG_FILLS = (
    # (column, tag name, SQL value); the numeric tags (min-age-N, min-height-N) are filled separately
    ("min_age", "18+", "18"),
    ("step_free", "step-free", "true"),
    ("step_free", "stairs", "false"),
    ("stroller_ok", "stroller-ok", "true"),
    ("stroller_ok", "no-stroller", "false"),
    ("effort", "long-walk", "'high'"),
    ("exposure", "indoor", "'indoor'"),
    ("exposure", "outdoor", "'outdoor'"),
    ("exposure", "covered", "'covered'"),
)


def upgrade() -> None:
    schema = "location"
    op.add_column("places", sa.Column("min_age", sa.Integer(), nullable=True), schema=schema)
    op.add_column("places", sa.Column("min_height_cm", sa.Integer(), nullable=True), schema=schema)
    op.add_column("places", sa.Column("step_free", sa.Boolean(), nullable=True), schema=schema)
    op.add_column("places", sa.Column("stroller_ok", sa.Boolean(), nullable=True), schema=schema)
    op.add_column("places", sa.Column("effort", sa.String(10), nullable=True), schema=schema)
    op.add_column("places", sa.Column("exposure", sa.String(10), nullable=True), schema=schema)
    op.add_column("places", sa.Column("visit_minutes", sa.Integer(), nullable=True), schema=schema)
    op.create_check_constraint("ck_places_min_age", "places", "min_age IS NULL OR min_age BETWEEN 0 AND 120", schema=schema)
    op.create_check_constraint(
        "ck_places_min_height_cm", "places", "min_height_cm IS NULL OR min_height_cm BETWEEN 30 AND 250", schema=schema
    )
    op.create_check_constraint(
        "ck_places_effort", "places", "effort IS NULL OR effort IN ('low', 'medium', 'high')", schema=schema
    )
    op.create_check_constraint(
        "ck_places_exposure", "places", "exposure IS NULL OR exposure IN ('indoor', 'outdoor', 'covered')", schema=schema
    )
    op.create_check_constraint(
        "ck_places_visit_minutes", "places", "visit_minutes IS NULL OR visit_minutes BETWEEN 1 AND 1440", schema=schema
    )

    bind = op.get_bind()
    for column, tag, value in _TAG_FILLS:
        bind.execute(sa.text(_fill(column, "t.name = :tag", value)), {"tag": tag})
    bind.execute(sa.text(_fill("min_age", "t.name ~ '^min-age-[0-9]{1,3}$'", "substring(t.name from '[0-9]+')::int")))
    bind.execute(
        sa.text(_fill("min_height_cm", "t.name ~ '^min-height-[0-9]{2,3}$'", "substring(t.name from '[0-9]+')::int"))
    )


def _fill(column: str, condition: str, value: str) -> str:
    """UPDATE one column from a place tag, only where it is still null (several tags: the first filled wins).

    The tag name is matched lowercase: tags are stored that way (`normalize_tag_name`)."""
    return (
        f"UPDATE location.places p SET {column} = {value} "
        "FROM travel.places_tags pt JOIN travel.tags t ON t.id = pt.tag_id "
        f"WHERE pt.place_id = p.id AND p.{column} IS NULL AND {condition}"
    )


def downgrade() -> None:
    schema = "location"
    for name in ("ck_places_visit_minutes", "ck_places_exposure", "ck_places_effort", "ck_places_min_height_cm", "ck_places_min_age"):
        op.drop_constraint(name, "places", schema=schema, type_="check")
    for column in ("visit_minutes", "exposure", "effort", "stroller_ok", "step_free", "min_height_cm", "min_age"):
        op.drop_column("places", column, schema=schema)
