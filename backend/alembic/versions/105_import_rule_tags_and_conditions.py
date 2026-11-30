"""Import rules: tags and account / date range / direction conditions

Upgrade: `finance.import_rules` gains `account_id` (CASCADE: SET NULL would silently widen the rule to every account),
`date_from` / `date_to` (inclusive, compared with the row's posted date) and `direction` (`expense` / `income`), all
nullable (`NULL` = any). `pattern` becomes nullable, so a rule can match on its other conditions alone (a CHECK keeps at
least one condition on every rule). New `finance.import_rules_tags (rule_id, tag_id)`, both FKs CASCADE: tags every
matching rule adds to an imported row.

Downgrade: drops the tags table and the new columns; rules without a pattern are deleted first, since `pattern` goes back
to NOT NULL.

Revision ID: 105
Revises: 104
Create Date: 2026-11-30
"""
import sqlalchemy as sa
from alembic import op

revision = "105"
down_revision = "104"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "import_rules",
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("finance.accounts.id", ondelete="CASCADE"), nullable=True),
        schema="finance",
    )
    op.add_column("import_rules", sa.Column("date_from", sa.Date(), nullable=True), schema="finance")
    op.add_column("import_rules", sa.Column("date_to", sa.Date(), nullable=True), schema="finance")
    op.add_column("import_rules", sa.Column("direction", sa.String(length=10), nullable=True), schema="finance")
    op.alter_column("import_rules", "pattern", existing_type=sa.String(length=255), nullable=True, schema="finance")
    op.create_check_constraint(
        "ck_import_rules_condition",
        "import_rules",
        "pattern IS NOT NULL OR amount IS NOT NULL OR account_id IS NOT NULL "
        "OR date_from IS NOT NULL OR date_to IS NOT NULL",
        schema="finance",
    )
    op.create_check_constraint(
        "ck_import_rules_dates",
        "import_rules",
        "date_from IS NULL OR date_to IS NULL OR date_from <= date_to",
        schema="finance",
    )
    op.create_check_constraint(
        "ck_import_rules_direction",
        "import_rules",
        "direction IS NULL OR direction IN ('expense', 'income')",
        schema="finance",
    )

    op.create_table(
        "import_rules_tags",
        sa.Column(
            "rule_id",
            sa.Integer(),
            sa.ForeignKey("finance.import_rules.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id",
            sa.Integer(),
            sa.ForeignKey("finance.tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        schema="finance",
    )


def downgrade() -> None:
    op.drop_table("import_rules_tags", schema="finance")
    op.drop_constraint("ck_import_rules_direction", "import_rules", schema="finance", type_="check")
    op.drop_constraint("ck_import_rules_dates", "import_rules", schema="finance", type_="check")
    op.drop_constraint("ck_import_rules_condition", "import_rules", schema="finance", type_="check")
    op.execute("DELETE FROM finance.import_rules WHERE pattern IS NULL")
    op.alter_column("import_rules", "pattern", existing_type=sa.String(length=255), nullable=False, schema="finance")
    op.drop_column("import_rules", "direction", schema="finance")
    op.drop_column("import_rules", "date_to", schema="finance")
    op.drop_column("import_rules", "date_from", schema="finance")
    op.drop_column("import_rules", "account_id", schema="finance")
