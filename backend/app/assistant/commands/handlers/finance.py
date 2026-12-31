import logging
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, get_args

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import build_model, parse_dt, parse_ids, parse_tags, require_int
from app.assistant.commands.handlers.finance_trends import TREND_COMMANDS, handle_finance_trends

logger = logging.getLogger(__name__)
from app.features.finance.accounts.schemas import AccountFilters
from app.features.finance.accounts.service import AccountService
from app.features.finance.budgets.service import BudgetTargetService
from app.features.finance.categories.service import CategoryService
from app.features.finance.installment_plans.service import InstallmentPlanService
from app.features.finance.recurring_transactions.schemas import RecurringTransactionFilters
from app.features.finance.recurring_transactions.service import RecurringTransactionService
from app.features.finance.transactions.bulk_edit_service import InvalidBulkEditError, TransactionBulkEditService
from app.features.finance.transactions.schemas import (
    AnalyticsFilters,
    BalanceForecastResponse,
    TransactionCreate,
    TransactionBulkChanges,
    TransactionBulkEditRequest,
    TransactionFilters,
    TransactionTagsMode,
    TransactionUpdate,
)
from app.features.finance.transactions.service import TransactionService
from app.shared.utils.timezone import local_today
from app.shared.utils.timezone import local_naive_now


def _parse_decimal(value: str | None) -> Decimal | None:
    if not value:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _amount_filter(arguments: dict[str, Any], key: str) -> Decimal | None:
    """An amount bound for transaction_list: blank is unset, the sign is ignored, anything else is a 400."""
    raw = arguments.get(key)
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return abs(Decimal(str(raw).strip()))
    except InvalidOperation:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"--{key.replace('_', '-')} must be a number")


def _amount_bounds(arguments: dict[str, Any]) -> tuple[Decimal | None, Decimal | None]:
    exact = _amount_filter(arguments, "amount")
    low, high = _amount_filter(arguments, "min_amount"), _amount_filter(arguments, "max_amount")
    if exact is not None:
        if low is not None or high is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Use --amount or --min-amount/--max-amount, not both",
            )
        return exact, exact
    if low is not None and high is not None and low > high:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="--min-amount is above --max-amount")
    return low, high


def _parse_date(value: str | None) -> date | None:
    dt = parse_dt(value)
    return dt.date() if dt else None


async def _resolve_account_id(account_name: str | None, service: AccountService) -> int:
    accounts = await service.list(AccountFilters(is_active=True))
    if not accounts:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active accounts found")
    if account_name:
        match = next((a for a in accounts if account_name.lower() in a.name.lower()), None)
        if match:
            return match.id
    return accounts[0].id


async def _resolve_category_id(category_name: str | None, service: CategoryService) -> int:
    if not category_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A category is required")
    categories = await service.list()
    match = next((c for c in categories if category_name.lower() in c.name.lower()), None)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Category not found: {category_name}")
    return match.id


async def _tag_transactions(
    arguments: dict[str, Any], transaction_service: TransactionService, bulk_edit_service: TransactionBulkEditService | None,
) -> dict[str, Any]:
    if bulk_edit_service is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Tagging is not available here")
    ids = parse_ids(arguments.get("ids"))
    add, remove = parse_tags(arguments.get("add")), parse_tags(arguments.get("remove"))
    if not add and not remove:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Give --add and/or --remove tags")
    changes = build_model(TransactionBulkChanges, add_tags=add, remove_tags=remove)
    found = {txn_id: await transaction_service.get(txn_id) for txn_id in ids}
    missing = [txn_id for txn_id, txn in found.items() if txn is None]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transactions not found: {', '.join(str(i) for i in missing)}; nothing was changed",
        )
    request = build_model(TransactionBulkEditRequest, transaction_ids=ids, changes=changes)
    try:
        result = await bulk_edit_service.apply(request)
    except InvalidBulkEditError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    after = [await transaction_service.get(txn_id) for txn_id in ids]
    return {
        "changed": result.changed_count,
        "transactions": [
            {"id": t.id, "date": t.date.date().isoformat(), "currency": t.currency,
             "name": t.description or t.merchant or t.bank_description, "tags": t.tags}
            for t in after if t is not None
        ],
    }


_ANALYTICS_TAGS_MODES = ("all", "any")


def _parse_top_n(value: Any, default: int = 5) -> int:
    try:
        top_n = int(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"--top must be a number, not {value!r}")
    if not 1 <= top_n <= 50:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="--top must be between 1 and 50")
    return top_n


async def _spending_tags(arguments: dict[str, Any], transaction_service: TransactionService) -> dict[str, Any]:
    """Top tags by spend plus the tags that go together (pairs on the same expenses), both capped at --top."""
    tags_mode = arguments.get("tags_mode") or "all"
    if tags_mode not in _ANALYTICS_TAGS_MODES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"--tags-mode must be one of {', '.join(_ANALYTICS_TAGS_MODES)}"
        )
    top_n = _parse_top_n(arguments.get("top_n"))
    filters = AnalyticsFilters(
        period=arguments.get("period"),
        from_date=_parse_date(arguments.get("from_date")),
        to_date=_parse_date(arguments.get("to_date")),
        top_n=top_n,
        currency=arguments.get("currency") or "EUR",
        tags=parse_tags(arguments.get("tags")) or None,
        tags_mode=tags_mode,
    )
    by_tag = await transaction_service.spending_by_tag(filters)
    pairs = await transaction_service.tag_pairs(filters)
    return {
        "from_date": by_tag.from_date.isoformat(),
        "to_date": by_tag.to_date.isoformat(),
        "currency": by_tag.currency,
        "scoped_to_tags": filters.tags,
        "total_spend": str(by_tag.total_spend),
        "tagged_total": str(by_tag.tagged_total),
        "untagged_total": str(by_tag.untagged_total),
        "untagged_count": by_tag.untagged_count,
        "tag_count": len(by_tag.items),
        "top_tags": [i.model_dump(mode="json") for i in by_tag.items[:top_n]],
        "pair_count": len(pairs.items),
        "tag_pairs": [p.model_dump(mode="json") for p in pairs.items[:top_n]],
    }


def _resolve_year_month(period: str | None) -> str | None:
    """The "YYYY-MM" label the budget service expects, or None for today's cycle
    (which honours the finance cycle start day)."""
    if not period:
        return None
    dt = parse_dt(period) or parse_dt(f"{period}-01")
    return dt.strftime("%Y-%m") if dt else None


async def handle_finance(
    command: str,
    arguments: dict[str, Any],
    transaction_service: TransactionService,
    account_service: AccountService,
    budget_service: BudgetTargetService,
    recurring_service: RecurringTransactionService,
    category_service: CategoryService,
    bulk_edit_service: TransactionBulkEditService | None = None,
    installment_service: InstallmentPlanService | None = None,
) -> Any:
    logger.debug("handle_finance: command=%s args_keys=%s", command, list(arguments.keys()))

    if command in TREND_COMMANDS:
        return await handle_finance_trends(
            command, arguments, transaction_service, account_service, budget_service, category_service, installment_service,
        )

    # --- Transactions ---

    if command == "transaction_add":
        account_id = await _resolve_account_id(arguments.get("account"), account_service)
        amount = _parse_decimal(arguments.get("amount"))
        txn_date = parse_dt(arguments.get("date")) or parse_dt(arguments.get("deadline"))
        payload = TransactionCreate(
            account_id=account_id,
            date=txn_date or local_naive_now(),
            amount=amount or Decimal("0"),
            currency=arguments.get("currency", "EUR"),
            type=arguments.get("type", "expense"),
            description=arguments.get("description"),
            merchant=arguments.get("merchant"),
        )
        result = await transaction_service.create(payload)
        return result.model_dump(mode='json')

    if command == "transaction_list":
        tags_mode = arguments.get("tags_mode") or "all"
        if tags_mode not in get_args(TransactionTagsMode):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"--tags-mode must be one of {', '.join(get_args(TransactionTagsMode))}",
            )
        min_amount, max_amount = _amount_bounds(arguments)
        filters = TransactionFilters(
            limit=int(arguments.get("limit", 100)),
            type=arguments.get("type"),
            merchant=arguments.get("merchant"),
            search=arguments.get("search") or None,
            from_date=_parse_date(arguments.get("from_date")),
            to_date=_parse_date(arguments.get("to_date")),
            period=arguments.get("period"),
            currency=arguments.get("currency") or None,
            min_amount=min_amount,
            max_amount=max_amount,
            tags=parse_tags(arguments.get("tags")) or None,
            tags_mode=tags_mode,
        )
        results = await transaction_service.list(filters)
        return [r.model_dump(mode='json') for r in results]

    if command == "transaction_tag":
        return await _tag_transactions(arguments, transaction_service, bulk_edit_service)

    if command == "transaction_update":
        txn_id = require_int(arguments, "id")
        update_fields: dict[str, Any] = {}
        if "amount" in arguments:
            update_fields["amount"] = _parse_decimal(arguments["amount"])
        if "type" in arguments:
            update_fields["type"] = arguments["type"]
        if "merchant" in arguments:
            update_fields["merchant"] = arguments["merchant"]
        if "description" in arguments:
            update_fields["description"] = arguments["description"]
        if "date" in arguments:
            update_fields["date"] = parse_dt(arguments["date"])
        if "currency" in arguments:
            update_fields["currency"] = arguments["currency"]
        result = await transaction_service.update(txn_id, TransactionUpdate(**update_fields))
        if result is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Transaction {txn_id} not found")
        return result.model_dump(mode='json')

    if command == "transaction_delete":
        txn_id = require_int(arguments, "id")
        deleted = await transaction_service.delete(txn_id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Transaction {txn_id} not found")
        return {"deleted": True, "id": txn_id}

    # --- Budgets ---

    if command == "budget_set":
        category_id = await _resolve_category_id(arguments.get("category"), category_service)
        amount = _parse_decimal(arguments.get("amount"))
        result = await budget_service.set_target(category_id, amount)
        if result is None:
            return {"category_id": category_id, "amount": None, "cleared": True}
        return result.model_dump(mode='json')

    if command == "budget_status":
        year_month = _resolve_year_month(arguments.get("period"))
        results = await budget_service.get_status(year_month)
        if arguments.get("category"):
            category_id = await _resolve_category_id(arguments["category"], category_service)
            results = [r for r in results if r.category_id == category_id]
            return [r.model_dump(mode='json') for r in results]
        tag_results = await budget_service.get_tag_status(year_month)
        return [r.model_dump(mode='json') for r in results] + [r.model_dump(mode='json') for r in tag_results]

    # --- Analytics ---

    if command in ("spending_report", "spending_average", "spending_top"):
        filters = AnalyticsFilters(
            period=arguments.get("period"),
            from_date=_parse_date(arguments.get("from_date")),
            to_date=_parse_date(arguments.get("to_date")),
            merchant=arguments.get("merchant"),
            top_n=int(arguments.get("top_n", 5)),
        )
        if command == "spending_report":
            result = await transaction_service.spending_report(filters)
        elif command == "spending_average":
            result = await transaction_service.spending_average(filters)
        else:
            result = await transaction_service.spending_top(filters)
        return result.model_dump(mode='json')

    if command == "spending_tags":
        return await _spending_tags(arguments, transaction_service)

    if command == "balance_forecast":
        filters = AnalyticsFilters(period=arguments.get("period"))
        accounts = await account_service.list(AccountFilters(is_active=True))
        current_balance = sum(a.balance for a in accounts) if accounts else Decimal("0")
        active_recurring = await recurring_service.list(RecurringTransactionFilters(active=True))
        projected_income, projected_expenses, forecast_to = await transaction_service.balance_forecast(
            filters=filters,
            recurring_transactions=active_recurring,
        )
        return BalanceForecastResponse(
            current_balance=current_balance,
            projected_income=projected_income.quantize(Decimal("0.01")),
            projected_expenses=projected_expenses.quantize(Decimal("0.01")),
            projected_balance=(current_balance + projected_income - projected_expenses).quantize(Decimal("0.01")),
            currency="EUR",
            forecast_to=forecast_to,
        ).model_dump(mode='json')

    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown finance command: {command}")
