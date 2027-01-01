"""Culture schema and favourites (events advisor, phase 1)

Upgrade: creates the `culture` schema and `culture.favourites` (what the user likes or avoids: artists, works,
companies, venues, ...), unique on kind + normalized name, and grants the app user access to the schema.

Downgrade: drops the table and the schema.

Revision ID: 119
Revises: 118
Create Date: 2027-01-01
"""
import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import make_url

revision = "119"
down_revision = "118"
branch_labels = None
depends_on = None

_SCHEMA = "culture"
_KINDS = ("artist", "band", "work", "composer", "company", "director", "actor", "venue", "genre", "song")
_RATINGS = ("love", "like", "avoid")
_STATES = ("suggested", "confirmed", "removed")
_SOURCES = ("manual", "spotify", "lastfm", "export", "scout")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {_SCHEMA}")
    op.create_table(
        "favourites",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("normalized_name", sa.String(200), nullable=False),
        sa.Column("categories", postgresql.ARRAY(sa.String(10)), nullable=True),
        sa.Column("rating", sa.String(5), nullable=False, server_default="like"),
        sa.Column("state", sa.String(10), nullable=False, server_default="confirmed"),
        sa.Column("family", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("source", sa.String(10), nullable=False, server_default="manual"),
        sa.Column("external_id", sa.String(100), nullable=True),
        sa.Column("score", sa.Numeric(8, 2), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("kind", "normalized_name", name="uq_culture_favourites_kind_name"),
        sa.CheckConstraint(_in("kind", _KINDS), name="ck_culture_favourites_kind"),
        sa.CheckConstraint(_in("rating", _RATINGS), name="ck_culture_favourites_rating"),
        sa.CheckConstraint(_in("state", _STATES), name="ck_culture_favourites_state"),
        sa.CheckConstraint(_in("source", _SOURCES), name="ck_culture_favourites_source"),
        schema=_SCHEMA,
    )

    app_user = make_url(os.getenv("DATABASE_URL", "")).username
    if app_user:
        op.execute(f"GRANT USAGE ON SCHEMA {_SCHEMA} TO {app_user}")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {_SCHEMA} TO {app_user}")
        op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {_SCHEMA} TO {app_user}")
        op.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA {_SCHEMA} GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {app_user}"
        )
        op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {_SCHEMA} GRANT USAGE, SELECT ON SEQUENCES TO {app_user}")


def downgrade() -> None:
    op.drop_table("favourites", schema=_SCHEMA)
    op.execute(f"DROP SCHEMA IF EXISTS {_SCHEMA}")
