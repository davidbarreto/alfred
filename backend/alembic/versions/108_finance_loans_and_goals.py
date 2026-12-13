"""Finance loans, goals and goal plans (financial advisor v0)

Upgrade: `finance.loans` (a loan's terms and an optional statement anchor; balance, interest and payoff are computed,
never stored), `finance.goals` (buffer / pay_off / save) and `finance.goal_plans` (the monthly contribution chosen for a
goal, one active per goal), plus a nullable `interest_rate` on `finance.accounts` and `finance.installment_plans`.

Downgrade: drops the three tables and the two columns.

Revision ID: 108
Revises: 107
Create Date: 2026-12-13
"""
import sqlalchemy as sa
from alembic import op

revision = "108"
down_revision = "107"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "loans",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("lender", sa.String(255), nullable=True),
        sa.Column("principal", sa.Numeric(12, 2), nullable=False),
        sa.Column("annual_rate", sa.Numeric(6, 3), nullable=False),
        sa.Column("apr", sa.Numeric(6, 3), nullable=True),
        sa.Column("start_date", sa.Date, nullable=False),
        sa.Column("term_months", sa.Integer, nullable=False),
        sa.Column("monthly_payment", sa.Numeric(12, 2), nullable=False),
        sa.Column("early_repayment_fee_percent", sa.Numeric(5, 2), nullable=True),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("balance_left", sa.Numeric(12, 2), nullable=True),
        sa.Column("balance_as_of", sa.Date, nullable=True),
        sa.Column("payment_recurring_id", sa.Integer, sa.ForeignKey("finance.recurring_transactions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("payment_category_id", sa.Integer, sa.ForeignKey("finance.categories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("payment_merchant_pattern", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('active', 'closed')", name="ck_loans_status"),
        schema="finance",
    )
    op.create_table(
        "goals",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("target_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("target_date", sa.Date, nullable=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("finance.accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("loan_id", sa.Integer, sa.ForeignKey("finance.loans.id", ondelete="CASCADE"), nullable=True),
        sa.Column("priority", sa.Integer, nullable=False, server_default="100"),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('buffer', 'pay_off', 'save')", name="ck_goals_kind"),
        sa.CheckConstraint("status IN ('active', 'achieved', 'archived')", name="ck_goals_status"),
        schema="finance",
    )
    op.create_table(
        "goal_plans",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("goal_id", sa.Integer, sa.ForeignKey("finance.goals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("monthly_contribution", sa.Numeric(12, 2), nullable=False),
        sa.Column("assumptions", sa.Text, nullable=True),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        schema="finance",
    )
    op.create_index(
        "uq_goal_plans_one_active", "goal_plans", ["goal_id"], unique=True, schema="finance",
        postgresql_where=sa.text("active"),
    )
    op.add_column("accounts", sa.Column("interest_rate", sa.Numeric(6, 3), nullable=True), schema="finance")
    op.add_column("installment_plans", sa.Column("interest_rate", sa.Numeric(6, 3), nullable=True), schema="finance")


def downgrade() -> None:
    op.drop_column("installment_plans", "interest_rate", schema="finance")
    op.drop_column("accounts", "interest_rate", schema="finance")
    op.drop_index("uq_goal_plans_one_active", table_name="goal_plans", schema="finance")
    op.drop_table("goal_plans", schema="finance")
    op.drop_table("goals", schema="finance")
    op.drop_table("loans", schema="finance")
