"""Match installment plans by their statement form, not the bare plan number or merchant name

Revision ID: 116
Revises: 115
"""
from alembic import op

revision = "116"
down_revision = "115"
branch_labels = None
depends_on = None

# What follows the merchant name on an installment line (Banco Inter, Nubank). A merchant rule gets the
# suffix that its own plan's linked rows carry.
_SUFFIXES = (" (Parcela", " - Parcela")


def upgrade() -> None:
    op.execute(
        """
        UPDATE finance.import_rules AS r SET pattern = '(' || p.plan_ref || '/'
        FROM finance.installment_plans AS p
        WHERE r.installment_plan_id = p.id AND p.plan_ref ~ '^[0-9]+$' AND r.pattern = p.plan_ref
        """
    )
    for suffix in _SUFFIXES:
        op.execute(
            f"""
            UPDATE finance.import_rules AS r SET pattern = p.plan_ref || '{suffix}'
            FROM finance.installment_plans AS p
            WHERE r.installment_plan_id = p.id AND r.pattern = p.plan_ref AND EXISTS (
                SELECT 1 FROM finance.transactions AS t
                WHERE t.installment_plan_id = p.id
                  AND position(lower(p.plan_ref || '{suffix}') IN lower(t.bank_description)) > 0
            )
            """
        )


def downgrade() -> None:
    op.execute(
        """
        UPDATE finance.import_rules AS r SET pattern = p.plan_ref
        FROM finance.installment_plans AS p
        WHERE r.installment_plan_id = p.id AND p.plan_ref ~ '^[0-9]+$' AND r.pattern = '(' || p.plan_ref || '/'
        """
    )
    for suffix in _SUFFIXES:
        op.execute(
            f"""
            UPDATE finance.import_rules AS r SET pattern = p.plan_ref
            FROM finance.installment_plans AS p
            WHERE r.installment_plan_id = p.id AND r.pattern = p.plan_ref || '{suffix}'
            """
        )
