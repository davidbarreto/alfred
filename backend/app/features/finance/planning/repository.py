from datetime import date
from decimal import Decimal

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.tags.tables import FinanceTag
from app.features.finance.transactions.repository import _spend_condition
from app.features.finance.transactions.tables import Transaction

CURRENCY = "EUR"
TRIP_TAG = "travel"


class PlanningRepository:
    """Monthly income and expense totals for the financial advisor, in EUR."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def monthly_flow(
        self,
        from_date: date,
        to_date: date,
        excluded_account_ids: list[int],
        committed_merchants: list[str],
        committed_category_ids: list[int],
        committed_merchant_patterns: list[str],
    ) -> list[tuple[str, Decimal, Decimal, Decimal]]:
        """(month, income, expenses, committed expenses) per month that has any. Transfers confirmed against another
        account are not spending (see `_spend_condition`); expenses tagged as trip spend are left out, since they
        are not the everyday cost of living. Committed means linked to an installment plan, or matching an active
        recurring rule's merchant or a loan's payment link."""
        month = func.date_trunc("month", Transaction.date)
        spend = func.abs(Transaction.amount)
        trip = Transaction.tags.any(func.lower(FinanceTag.name) == TRIP_TAG)
        committed_conditions = [Transaction.installment_plan_id.is_not(None)]
        if committed_merchants:
            committed_conditions.append(func.lower(Transaction.merchant).in_(committed_merchants))
        if committed_category_ids:
            committed_conditions.append(Transaction.category_id.in_(committed_category_ids))
        for pattern in committed_merchant_patterns:
            committed_conditions.append(func.lower(func.coalesce(Transaction.merchant, "")).contains(pattern, autoescape=True))
            committed_conditions.append(func.lower(func.coalesce(Transaction.description, "")).contains(pattern, autoescape=True))
        committed = or_(*committed_conditions)

        in_scope = [
            Transaction.currency == CURRENCY,
            Transaction.date >= from_date,
            Transaction.date <= to_date,
        ]
        if excluded_account_ids:
            in_scope.append(Transaction.account_id.notin_(excluded_account_ids))

        expense_rows = (
            await self._session.execute(
                select(
                    month,
                    func.coalesce(func.sum(spend), 0),
                    func.coalesce(func.sum(case((committed, spend), else_=0)), 0),
                )
                .where(_spend_condition("expense"), ~trip, *in_scope)
                .group_by(month)
            )
        ).all()
        income_rows = (
            await self._session.execute(
                select(month, func.coalesce(func.sum(Transaction.amount), 0))
                .where(_spend_condition("income"), *in_scope)
                .group_by(month)
            )
        ).all()
        expenses = {row[0].strftime("%Y-%m"): (Decimal(str(row[1])), Decimal(str(row[2]))) for row in expense_rows}
        income = {row[0].strftime("%Y-%m"): Decimal(str(row[1])) for row in income_rows}
        return [
            (period, income.get(period, Decimal("0")), *expenses.get(period, (Decimal("0"), Decimal("0"))))
            for period in sorted(set(expenses) | set(income))
        ]
