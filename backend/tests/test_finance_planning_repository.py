from datetime import date
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql

from app.features.finance.planning.repository import PlanningRepository


async def test_monthly_flow_compiles_for_postgres_and_scopes_the_queries():
    """A mocked session cannot catch SQL mistakes, so compile what the repository sends against the real dialect."""
    session = AsyncMock()
    session.execute.return_value = MagicMock(all=lambda: [])
    repo = PlanningRepository(session)

    rows = await repo.monthly_flow(date(2026, 1, 1), date(2026, 11, 30), [9], ["landlord"], [4], ["car loan"])

    assert rows == []
    expense_sql, income_sql = (
        str(call.args[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        for call in session.execute.await_args_list
    )
    assert "date_trunc('month'" in expense_sql
    assert "installment_plan_id IS NOT NULL" in expense_sql
    assert "lower(finance.transactions.merchant) IN ('landlord')" in expense_sql
    assert "LIKE '%%' || 'car loan' || '%%' ESCAPE '/'" in expense_sql
    assert "finance.transactions.account_id NOT IN (9)" in expense_sql and "NOT IN (9)" in income_sql
    assert "'travel'" in expense_sql and "'travel'" not in income_sql


async def test_monthly_flow_merges_income_and_expense_months():
    from datetime import datetime
    from decimal import Decimal

    session = AsyncMock()
    session.execute.side_effect = [
        MagicMock(all=lambda: [(datetime(2026, 10, 1), 1000, 400)]),
        MagicMock(all=lambda: [(datetime(2026, 10, 1), 2000), (datetime(2026, 11, 1), 2100)]),
    ]

    rows = await PlanningRepository(session).monthly_flow(date(2026, 1, 1), date(2026, 11, 30), [], [], [], [])

    assert rows == [
        ("2026-10", Decimal("2000"), Decimal("1000"), Decimal("400")),
        ("2026-11", Decimal("2100"), Decimal("0"), Decimal("0")),
    ]
