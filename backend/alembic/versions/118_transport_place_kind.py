"""Place kind for airports, stations and ferry terminals

Adds `transport` to the fixed set of `location.places` kinds (CHECK `ck_places_kind`).

Revision ID: 118
Revises: 117
Create Date: 2027-01-01
"""
from alembic import op

revision = "118"
down_revision = "117"
branch_labels = None
depends_on = None

OLD_KINDS = (
    "home", "work", "school", "gym", "sports", "supermarket", "pharmacy", "bakery", "market", "mall", "variety_store",
    "hardware_store", "shop", "restaurant", "cafe", "health", "park", "playground", "venue", "hotel", "activity",
    "museum", "attraction", "other",
)
PLACE_KINDS = (*OLD_KINDS[:OLD_KINDS.index("hotel") + 1], "transport", *OLD_KINDS[OLD_KINDS.index("hotel") + 1:])


def _set_kind_check(kinds: tuple[str, ...]) -> None:
    op.drop_constraint("ck_places_kind", "places", schema="location", type_="check")
    values = ", ".join(f"'{kind}'" for kind in kinds)
    op.create_check_constraint("ck_places_kind", "places", f"kind IN ({values})", schema="location")


def upgrade() -> None:
    _set_kind_check(PLACE_KINDS)


def downgrade() -> None:
    op.execute("UPDATE location.places SET kind = 'other' WHERE kind = 'transport'")
    _set_kind_check(OLD_KINDS)
