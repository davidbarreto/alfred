from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.assistant.commands.handlers.finance import handle_finance
from app.features.finance.budgets.schemas import BudgetHistoryCycle, CategoryAverageSpend
from app.features.finance.installment_plans.schemas import InstallmentPlanRead
from app.features.finance.transactions.schemas import (
    AccountSpendingItem,
    IncomeExpenseOverTimeItem,
    IncomeExpenseOverTimeResponse,
    NetWorthHistoryItem,
    NetWorthHistoryResponse,
    SpendingByAccountResponse,
    SpendingOverTimeItem,
    SpendingOverTimeResponse,
    TransactionCoverageResponse,
)


def _account(account_id, name):
    account = MagicMock()
    account.id = account_id
    account.name = name
    return account


def _category(category_id, name):
    category = MagicMock()
    category.id = category_id
    category.name = name
    return category


@pytest.fixture
def services():
    accounts = AsyncMock()
    accounts.list.return_value = [_account(1, "Checking"), _account(2, "Savings Pot")]
    categories = AsyncMock()
    categories.list.return_value = [_category(7, "Groceries")]
    return {
        "transaction_service": AsyncMock(),
        "account_service": accounts,
        "budget_service": AsyncMock(),
        "recurring_service": AsyncMock(),
        "category_service": categories,
        "installment_service": AsyncMock(),
    }


async def _run(command, arguments, services):
    return await handle_finance(command, arguments, **services)


async def test_net_worth_defaults_to_monthly_eur(services):
    services["transaction_service"].net_worth_history.return_value = NetWorthHistoryResponse(
        items=[NetWorthHistoryItem(period="2026-11", total=Decimal("1000.00"))],
        from_date=None, to_date=date(2026, 12, 13), currency="EUR", group_by="month",
    )
    result = await _run("net_worth", {}, services)
    filters, group_by = services["transaction_service"].net_worth_history.call_args.args
    assert group_by == "month"
    assert filters.currency == "EUR"
    assert result["items"] == [{"period": "2026-11", "total": "1000.00"}]


async def test_net_worth_passes_dates_and_currency(services):
    services["transaction_service"].net_worth_history.return_value = NetWorthHistoryResponse(
        items=[], from_date=date(2026, 1, 1), to_date=date(2026, 6, 30), currency="PLN", group_by="day",
    )
    await _run("net_worth", {"from_date": "2026-01-01", "to_date": "2026-06-30", "currency": "pln", "group_by": "day"}, services)
    filters, group_by = services["transaction_service"].net_worth_history.call_args.args
    assert (filters.from_date, filters.to_date, filters.currency, group_by) == (date(2026, 1, 1), date(2026, 6, 30), "PLN", "day")


async def test_group_by_is_validated(services):
    with pytest.raises(HTTPException) as exc:
        await _run("net_worth", {"group_by": "week"}, services)
    assert exc.value.status_code == 400


async def test_spending_over_time_resolves_category_and_account(services):
    services["transaction_service"].spending_over_time.return_value = SpendingOverTimeResponse(
        items=[SpendingOverTimeItem(period="2026-11", total=Decimal("250.00"))],
        from_date=date(2026, 1, 1), to_date=date(2026, 12, 13), currency="EUR", group_by="month",
    )
    await _run("spending_over_time", {"period": "this year", "category": "grocer", "account": "check"}, services)
    filters, group_by = services["transaction_service"].spending_over_time.call_args.args
    assert (filters.category_id, filters.account_id, filters.period, group_by) == (7, 1, "this year", "month")


async def test_unknown_account_is_a_404_not_a_guess(services):
    with pytest.raises(HTTPException) as exc:
        await _run("spending_over_time", {"account": "nowhere"}, services)
    assert exc.value.status_code == 404


async def test_unknown_category_is_a_404(services):
    with pytest.raises(HTTPException) as exc:
        await _run("income_vs_expense", {"category": "nothing"}, services)
    assert exc.value.status_code == 404


async def test_income_vs_expense_returns_the_series(services):
    services["transaction_service"].income_vs_expense_over_time.return_value = IncomeExpenseOverTimeResponse(
        items=[IncomeExpenseOverTimeItem(period="2026-11", income=Decimal("3000"), expense=Decimal("2500"))],
        from_date=date(2026, 11, 1), to_date=date(2026, 11, 30), currency="EUR", group_by="month",
    )
    result = await _run("income_vs_expense", {}, services)
    assert result["items"][0]["income"] == "3000"


async def test_spending_by_account(services):
    services["transaction_service"].spending_by_account.return_value = SpendingByAccountResponse(
        items=[AccountSpendingItem(account_id=1, account_name="Checking", total=Decimal("10"), transaction_count=2)],
        from_date=date(2026, 12, 1), to_date=date(2026, 12, 31), currency="EUR",
    )
    result = await _run("spending_by_account", {}, services)
    assert result["items"][0]["account_name"] == "Checking"


async def test_income_report_uses_analytics_filters(services):
    services["transaction_service"].income_report.return_value = MagicMock(model_dump=lambda mode: {"total": "1"})
    assert await _run("income_report", {"period": "last month"}, services) == {"total": "1"}
    assert services["transaction_service"].income_report.call_args.args[0].period == "last month"


async def test_coverage_filters_by_account(services):
    services["transaction_service"].transaction_coverage.return_value = TransactionCoverageResponse(
        items=[], from_date=date(2026, 1, 1), to_date=date(2026, 12, 1), group_by="month", account_id=2,
    )
    await _run("coverage", {"account": "savings", "from_date": "2026-01-01"}, services)
    assert services["transaction_service"].transaction_coverage.call_args.args == (2, "month", date(2026, 1, 1), None)


async def test_budget_history_default_and_bounds(services):
    services["budget_service"].get_history.return_value = [
        BudgetHistoryCycle(year_month="2026-11", from_date=date(2026, 11, 1), to_date=date(2026, 11, 30), items=[]),
    ]
    result = await _run("budget_history", {}, services)
    services["budget_service"].get_history.assert_awaited_once_with(6)
    assert result[0]["year_month"] == "2026-11"
    for bad in ("0", "25", "abc"):
        with pytest.raises(HTTPException) as exc:
            await _run("budget_history", {"cycles": bad}, services)
        assert exc.value.status_code == 400


async def test_budget_averages_default_and_bounds(services):
    services["budget_service"].get_average_spend.return_value = [
        CategoryAverageSpend(category_id=7, category_name="Groceries", average=Decimal("320.50"), months=12),
    ]
    result = await _run("budget_averages", {"months": "6"}, services)
    services["budget_service"].get_average_spend.assert_awaited_once_with(6)
    assert result[0]["average"] == "320.50"
    with pytest.raises(HTTPException):
        await _run("budget_averages", {"months": "13"}, services)


def _plan(**overrides):
    values = dict(
        id=3, account_id=1, description="Laptop", total_installments=12, captured_installments=4, plan_ref=None,
        original_amount=Decimal("1200.00"), opened_date=date(2026, 8, 1), status="open",
        total_interest_paid=Decimal("0"), total_duty_paid=Decimal("0"), created_at="2026-08-01T00:00:00",
    )
    return InstallmentPlanRead(**{**values, **overrides})


async def test_installments_lists_open_plans_with_remaining(services):
    services["installment_service"].list.return_value = [_plan()]
    result = await _run("installments", {}, services)
    services["installment_service"].list.assert_awaited_once_with(account_id=None, status="open")
    assert result[0]["remaining_installments"] == 8
    assert result[0]["remaining_amount_estimate"] == "800.00"


async def test_installments_without_original_amount_has_no_estimate(services):
    services["installment_service"].list.return_value = [_plan(original_amount=None)]
    result = await _run("installments", {}, services)
    assert "remaining_amount_estimate" not in result[0]


async def test_installments_rejects_bad_status_and_missing_service(services):
    with pytest.raises(HTTPException) as exc:
        await _run("installments", {"status": "paused"}, services)
    assert exc.value.status_code == 400
    services["installment_service"] = None
    with pytest.raises(HTTPException) as exc:
        await _run("installments", {}, services)
    assert exc.value.status_code == 503
