"""Read-only trend commands of `alfred_finance` (net worth, monthly series, coverage, budget history, installments).

Thin wrappers over the existing analytics services so the financial advisor skill can reach what the
portal charts already show. Nothing here writes.
"""
import logging
from datetime import date
from typing import Any

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import parse_dt
from app.features.finance.accounts.schemas import AccountFilters
from app.features.finance.accounts.service import AccountService
from app.features.finance.budgets.service import BudgetTargetService
from app.features.finance.categories.service import CategoryService
from app.features.finance.installment_plans.schemas import InstallmentPlanRead
from app.features.finance.installment_plans.service import InstallmentPlanService
from app.features.finance.transactions.schemas import AnalyticsFilters, NetWorthFilters
from app.features.finance.transactions.service import TransactionService

logger = logging.getLogger(__name__)

TREND_COMMANDS = frozenset({
    "net_worth", "spending_over_time", "income_vs_expense", "spending_by_account", "income_report",
    "coverage", "budget_history", "budget_averages", "installments",
})

_GROUP_BY = ("day", "month")
_INSTALLMENT_STATUSES = ("open", "closed")


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _date(value: str | None) -> date | None:
    dt = parse_dt(value)
    return dt.date() if dt else None


def _group_by(arguments: dict[str, Any]) -> str:
    group_by = arguments.get("group_by") or "month"
    if group_by not in _GROUP_BY:
        raise _bad_request(f"--group-by must be one of {', '.join(_GROUP_BY)}")
    return group_by


def _bounded_int(arguments: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    raw = arguments.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except ValueError:
        raise _bad_request(f"--{key.replace('_', '-')} must be a whole number, not {raw!r}")
    if not low <= value <= high:
        raise _bad_request(f"--{key.replace('_', '-')} must be between {low} and {high}")
    return value


async def _find_account_id(name: str | None, account_service: AccountService) -> int | None:
    """An account named by a fragment of its name; unlike writes, an unknown name is a 404, never a guess."""
    if not name:
        return None
    accounts = await account_service.list(AccountFilters())
    match = next((a for a in accounts if name.lower() in a.name.lower()), None)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Account not found: {name}")
    return match.id


async def _find_category_id(name: str | None, category_service: CategoryService) -> int | None:
    if not name:
        return None
    categories = await category_service.list()
    match = next((c for c in categories if name.lower() in c.name.lower()), None)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Category not found: {name}")
    return match.id


def _installment_summary(plan: InstallmentPlanRead) -> dict[str, Any]:
    remaining = max(plan.total_installments - plan.captured_installments, 0)
    summary = plan.model_dump(mode="json", include={
        "id", "description", "status", "total_installments", "captured_installments", "opened_date",
        "original_amount", "total_interest_paid",
    })
    summary["remaining_installments"] = remaining
    if plan.original_amount is not None and plan.total_installments:
        # An even split of the original amount: an estimate, the real installments can differ.
        summary["remaining_amount_estimate"] = str(round(plan.original_amount / plan.total_installments * remaining, 2))
    return summary


async def handle_finance_trends(
    command: str,
    arguments: dict[str, Any],
    transaction_service: TransactionService,
    account_service: AccountService,
    budget_service: BudgetTargetService,
    category_service: CategoryService,
    installment_service: InstallmentPlanService | None,
) -> Any:
    logger.debug("handle_finance_trends: command=%s args_keys=%s", command, list(arguments.keys()))
    currency = arguments.get("currency") or "EUR"

    if command == "net_worth":
        nw_filters = NetWorthFilters(from_date=_date(arguments.get("from_date")), to_date=_date(arguments.get("to_date")), currency=currency)
        return (await transaction_service.net_worth_history(nw_filters, _group_by(arguments))).model_dump(mode="json")

    if command == "coverage":
        account_id = await _find_account_id(arguments.get("account"), account_service)
        result = await transaction_service.transaction_coverage(
            account_id, _group_by(arguments), _date(arguments.get("from_date")), _date(arguments.get("to_date")),
        )
        return result.model_dump(mode="json")

    if command == "budget_history":
        cycles = _bounded_int(arguments, "cycles", 6, 1, 24)
        return [c.model_dump(mode="json") for c in await budget_service.get_history(cycles)]

    if command == "budget_averages":
        months = _bounded_int(arguments, "months", 12, 1, 12)
        return [a.model_dump(mode="json") for a in await budget_service.get_average_spend(months)]

    if command == "installments":
        if installment_service is None:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Installments are not available here")
        plan_status = arguments.get("status") or "open"
        if plan_status not in _INSTALLMENT_STATUSES:
            raise _bad_request(f"--status must be one of {', '.join(_INSTALLMENT_STATUSES)}")
        account_id = await _find_account_id(arguments.get("account"), account_service)
        plans = await installment_service.list(account_id=account_id, status=plan_status)
        return [_installment_summary(p) for p in plans]

    filters = AnalyticsFilters(
        period=arguments.get("period"),
        from_date=_date(arguments.get("from_date")),
        to_date=_date(arguments.get("to_date")),
        category_id=await _find_category_id(arguments.get("category"), category_service),
        account_id=await _find_account_id(arguments.get("account"), account_service),
        currency=currency,
    )
    if command == "spending_over_time":
        return (await transaction_service.spending_over_time(filters, _group_by(arguments))).model_dump(mode="json")
    if command == "income_vs_expense":
        return (await transaction_service.income_vs_expense_over_time(filters, _group_by(arguments))).model_dump(mode="json")
    if command == "spending_by_account":
        return (await transaction_service.spending_by_account(filters)).model_dump(mode="json")
    if command == "income_report":
        return (await transaction_service.income_report(filters)).model_dump(mode="json")

    raise _bad_request(f"Unknown finance command: {command}")
