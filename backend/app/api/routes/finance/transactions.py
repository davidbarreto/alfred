from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.auth import require_auth
from app.dependencies import (
    AccountServiceDep,
    RecurringTransactionServiceDep,
    TransactionBulkEditServiceDep,
    TransactionServiceDep,
)
from app.features.finance.transactions.schemas import (
    GLOBAL_CURRENCY,
    AnalyticsFilters,
    BalanceForecastResponse,
    IncomeExpenseOverTimeResponse,
    NetWorthFilters,
    NetWorthHistoryResponse,
    SpendingAverageResponse,
    SpendingByAccountResponse,
    SpendingByCategoryResponse,
    SpendingByTagResponse,
    SpendingOverTimeResponse,
    SpendingReportResponse,
    SpendingTopResponse,
    TagPairsResponse,
    TagSpendingOverTimeResponse,
    TransactionBackfillEurResponse,
    TransactionBulkEditPreview,
    TransactionBulkEditPreviewRequest,
    TransactionBulkEditRequest,
    TransactionBulkEditResult,
    TransactionBulkRevertRequest,
    TransactionBulkRevertResult,
    TransactionCoverageResponse,
    TransactionCreate,
    TransactionFilters,
    TransactionRead,
    TransactionSumResponse,
    TransactionUpdate,
    TransferLinkRequest,
    TransferMatchCandidate,
)
from app.features.finance.transactions.bulk_edit_service import InvalidBulkEditError
from app.features.finance.transactions.service import TransferMatchError

router = APIRouter(prefix="/finance/transactions", tags=["finance"], dependencies=[Depends(require_auth)])


@router.post("", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
async def create_transaction(request: TransactionCreate, service: TransactionServiceDep):
    return await service.create(request)


@router.get("", response_model=list[TransactionRead])
async def list_transactions(
    service: TransactionServiceDep, filters: TransactionFilters = Depends()
):
    return await service.list(filters)


@router.get("/sum", response_model=TransactionSumResponse)
async def transactions_sum(
    service: TransactionServiceDep, filters: TransactionFilters = Depends()
):
    return await service.filtered_sum(filters)


@router.post("/bulk-edit/preview", response_model=TransactionBulkEditPreview)
async def preview_bulk_edit(request: TransactionBulkEditPreviewRequest, service: TransactionBulkEditServiceDep):
    try:
        return await service.preview(request)
    except InvalidBulkEditError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message)


@router.post("/bulk-edit", response_model=TransactionBulkEditResult)
async def bulk_edit_transactions(request: TransactionBulkEditRequest, service: TransactionBulkEditServiceDep):
    try:
        return await service.apply(request)
    except InvalidBulkEditError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message)


@router.post("/bulk-edit/revert", response_model=TransactionBulkRevertResult)
async def revert_bulk_edit(request: TransactionBulkRevertRequest, service: TransactionBulkEditServiceDep):
    try:
        return await service.revert(request)
    except InvalidBulkEditError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message)


@router.post("/backfill-eur", response_model=TransactionBackfillEurResponse)
async def backfill_eur(
    service: TransactionServiceDep,
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000,
):
    return await service.backfill_amount_eur(batch_size=limit)


@router.get("/by-category", response_model=SpendingByCategoryResponse)
async def spending_by_category(
    service: TransactionServiceDep, filters: AnalyticsFilters = Depends()
):
    return await service.spending_by_category(filters)


@router.get("/over-time", response_model=SpendingOverTimeResponse)
async def spending_over_time(
    service: TransactionServiceDep,
    filters: AnalyticsFilters = Depends(),
    group_by: Annotated[Literal["day", "month"], Query()] = "day",
):
    return await service.spending_over_time(filters, group_by)


@router.get("/by-tag", response_model=SpendingByTagResponse)
async def spending_by_tag(
    service: TransactionServiceDep, filters: AnalyticsFilters = Depends()
):
    return await service.spending_by_tag(filters)


@router.get("/by-tag/over-time", response_model=TagSpendingOverTimeResponse)
async def tag_spending_over_time(
    service: TransactionServiceDep,
    filters: AnalyticsFilters = Depends(),
    group_by: Annotated[Literal["day", "month"], Query()] = "month",
):
    """Spend over time of the top_n tags (default 5) by spend in the range."""
    return await service.tag_spending_over_time(filters, group_by)


@router.get("/tag-pairs", response_model=TagPairsResponse)
async def tag_pairs(
    service: TransactionServiceDep,
    filters: AnalyticsFilters = Depends(),
    min_count: Annotated[int, Query(ge=1)] = 1,
):
    """Tags that go together: pairs of tags carried by the same expenses."""
    return await service.tag_pairs(filters, min_count)


@router.get("/coverage", response_model=TransactionCoverageResponse)
async def transaction_coverage(
    service: TransactionServiceDep,
    account_id: Annotated[int | None, Query()] = None,
    group_by: Annotated[Literal["day", "month"], Query()] = "month",
    from_date: Annotated[date | None, Query()] = None,
    to_date: Annotated[date | None, Query()] = None,
):
    return await service.transaction_coverage(account_id, group_by, from_date, to_date)


@router.get("/by-account", response_model=SpendingByAccountResponse)
async def spending_by_account(
    service: TransactionServiceDep, filters: AnalyticsFilters = Depends()
):
    return await service.spending_by_account(filters)


@router.get("/income-vs-expense-over-time", response_model=IncomeExpenseOverTimeResponse)
async def income_vs_expense_over_time(
    service: TransactionServiceDep,
    filters: AnalyticsFilters = Depends(),
    group_by: Annotated[Literal["day", "month"], Query()] = "day",
):
    return await service.income_vs_expense_over_time(filters, group_by)


@router.get("/net-worth", response_model=NetWorthHistoryResponse)
async def net_worth_history(
    service: TransactionServiceDep,
    filters: NetWorthFilters = Depends(),
    group_by: Annotated[Literal["day", "month"], Query()] = "month",
):
    return await service.net_worth_history(filters, group_by)


@router.get("/report", response_model=SpendingReportResponse)
async def spending_report(
    service: TransactionServiceDep, filters: AnalyticsFilters = Depends()
):
    return await service.spending_report(filters)


@router.get("/income-report", response_model=SpendingReportResponse)
async def income_report(
    service: TransactionServiceDep, filters: AnalyticsFilters = Depends()
):
    return await service.income_report(filters)


@router.get("/average", response_model=SpendingAverageResponse)
async def spending_average(
    service: TransactionServiceDep, filters: AnalyticsFilters = Depends()
):
    return await service.spending_average(filters)


@router.get("/top", response_model=SpendingTopResponse)
async def spending_top(
    service: TransactionServiceDep, filters: AnalyticsFilters = Depends()
):
    return await service.spending_top(filters)


@router.get("/forecast", response_model=BalanceForecastResponse)
async def balance_forecast(
    filters: AnalyticsFilters = Depends(),
    txn_service: TransactionServiceDep = None,
    account_service: AccountServiceDep = None,
    recurring_service: RecurringTransactionServiceDep = None,
):
    if filters.currency == GLOBAL_CURRENCY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Forecast is not supported for the Global currency view",
        )

    from app.features.finance.accounts.schemas import AccountFilters
    from app.features.finance.recurring_transactions.schemas import RecurringTransactionFilters

    accounts = await account_service.list(AccountFilters(is_active=True))
    accounts = [a for a in accounts if a.currency == filters.currency]
    current_balance = sum(a.balance for a in accounts) if accounts else Decimal("0")

    rt_filters = RecurringTransactionFilters(active=True)
    active_recurring = [
        rt for rt in await recurring_service.list(rt_filters)
        if rt.currency == filters.currency
    ]

    # Resolve raw ORM objects for the service calculation
    from app.features.finance.recurring_transactions.repository import RecurringTransactionRepository
    from app.db.session import get_session

    projected_income, projected_expenses, forecast_to = await txn_service.balance_forecast(
        filters=filters,
        recurring_transactions=active_recurring,
    )

    return BalanceForecastResponse(
        current_balance=current_balance,
        projected_income=projected_income.quantize(Decimal("0.01")),
        projected_expenses=projected_expenses.quantize(Decimal("0.01")),
        projected_balance=(current_balance + projected_income - projected_expenses).quantize(Decimal("0.01")),
        currency=filters.currency,
        forecast_to=forecast_to,
    )


@router.get("/{transaction_id}/transfer-candidates", response_model=list[TransferMatchCandidate])
async def get_transfer_candidates(transaction_id: int, service: TransactionServiceDep):
    return await service.get_transfer_match_candidates(transaction_id)


@router.get("/{transaction_id}/search-link-candidates", response_model=list[TransferMatchCandidate])
async def search_link_candidates(
    transaction_id: int,
    service: TransactionServiceDep,
    q: Annotated[str, Query()] = "",
):
    return await service.search_link_candidates(transaction_id, q)


@router.get("/{transaction_id}/related", response_model=TransactionRead | None)
async def get_related_transaction(transaction_id: int, service: TransactionServiceDep):
    txn = await service.get(transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return await service.get_related(transaction_id)


@router.post("/{transaction_id}/link-transfer", response_model=TransactionRead)
async def link_transfer(
    transaction_id: int, request: TransferLinkRequest, service: TransactionServiceDep
):
    try:
        return await service.link_transfer(transaction_id, request.counterpart_transaction_id)
    except TransferMatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message)


@router.post("/{transaction_id}/auto-mirror-transfer", response_model=TransactionRead)
async def auto_mirror_transfer(transaction_id: int, service: TransactionServiceDep):
    try:
        return await service.auto_create_transfer_mirror(transaction_id)
    except TransferMatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message)


@router.get("/{transaction_id}", response_model=TransactionRead)
async def get_transaction(transaction_id: int, service: TransactionServiceDep):
    txn = await service.get(transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return txn


@router.patch("/{transaction_id}", response_model=TransactionRead)
async def update_transaction(
    transaction_id: int, request: TransactionUpdate, service: TransactionServiceDep
):
    txn = await service.update(transaction_id, request)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return txn


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transaction(transaction_id: int, service: TransactionServiceDep):
    deleted = await service.delete(transaction_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
