import asyncio
import html
import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.datastructures import QueryParams

import app.client as api
from app.templates_config import templates
from app.shared.forward import error_detail, forward, safe_get
from app.shared.timezone import local_today

router = APIRouter(prefix="/finance")

_PAGE_SIZE = 20
_IMPORT_COMMIT_TIMEOUT = 60.0


def _parse_txn_query(request: Request) -> tuple[dict, int]:
    return _parse_txn_params(request.query_params)


def _parse_txn_params(qp: QueryParams) -> tuple[dict, int]:
    filters = {
        "type": qp.get("type") or None,
        "category_id": qp.get("category_id") or None,
        "uncategorized": qp.get("uncategorized") or None,
        "tags": qp.getlist("tags") or None,
        "tags_mode": qp.get("tags_mode") or None,
        "account_id": qp.get("account_id") or None,
        "merchant": qp.get("merchant") or None,
        "search": qp.get("search") or None,
        "from_date": qp.get("from_date") or None,
        "to_date": qp.get("to_date") or None,
        "currency": qp.get("currency") or None,
        "min_amount": qp.get("min_amount") or None,
        "max_amount": qp.get("max_amount") or None,
        "unconfirmed_transfer": qp.get("unconfirmed_transfer") or None,
        "sort": qp.get("sort") or None,
    }
    offset = max(0, int(qp.get("offset", "0") or "0"))
    return filters, offset


def _build_txn_params(filters: dict, offset: int) -> dict:
    params: dict = {"limit": _PAGE_SIZE + 1, "offset": offset}
    params.update({k: v for k, v in filters.items() if v})
    return params


def _pagination(items: list, offset: int) -> tuple[list, bool, bool]:
    has_next = len(items) > _PAGE_SIZE
    return items[:_PAGE_SIZE], has_next, offset > 0


async def _currency_symbols() -> dict[str, str]:
    try:
        currencies = await api.get("/finance/currencies")
    except httpx.HTTPError:
        return {}
    return {c["code"]: c["symbol"] for c in currencies if c.get("symbol")}


async def _txn_list_context(filters: dict, offset: int) -> dict:
    try:
        raw = await api.get("/finance/transactions", params=_build_txn_params(filters, offset))
    except httpx.HTTPError:
        raw = []
    transactions, has_next, has_prev = _pagination(raw, offset)

    # Net total across every page of this exact filtered result, not just the
    # page currently on screen -- a dedicated aggregate query, not a client sum.
    txn_sum = None
    try:
        txn_sum = await api.get(
            "/finance/transactions/sum", params={k: v for k, v in filters.items() if v}
        )
    except httpx.HTTPError:
        pass

    categories, tags, txn_accounts, plans = [], [], [], []
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    try:
        tags = await api.get("/finance/tags")
    except httpx.HTTPError:
        pass
    try:
        txn_accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    try:
        plans = await api.get("/finance/installment-plans")
    except httpx.HTTPError:
        pass

    return {
        "transactions": transactions,
        "has_next": has_next,
        "has_prev": has_prev,
        "txn_sum": txn_sum,
        "categories": categories,
        "tags": tags,
        "accounts": txn_accounts,
        "categories_by_id": {c["id"]: c["name"] for c in categories},
        "accounts_by_id": {a["id"]: a["name"] for a in txn_accounts},
        "plans_by_id": {p["id"]: p["description"] for p in plans},
        "currency_symbols": await _currency_symbols(),
        "query_filters": filters,
        "query_offset": offset,
        "page_size": _PAGE_SIZE,
        "filters_qs": urlencode({**{k: v for k, v in filters.items() if v}, "offset": offset}, doseq=True),
    }


_MONTH_GROUPING_THRESHOLD_DAYS = 60


def _range_params(request: Request) -> dict:
    """Resolve the active date range: explicit query params win, otherwise fall back to
    whatever range was last used in this session, otherwise default to this month.
    Whatever is resolved is saved back to the session so the choice survives a new visit.
    """
    qp = request.query_params
    from_date = qp.get("from_date")
    to_date = qp.get("to_date")
    period = qp.get("period")
    if from_date and to_date:
        params = {"from_date": from_date, "to_date": to_date}
    elif period:
        params = {"period": period}
    else:
        params = request.session.get("finance_range") or {"period": "this month"}
    request.session["finance_range"] = params
    return params


def _resolve_currency(request: Request) -> str:
    """Same persistence pattern as _range_params, for the currency toggle."""
    raw = request.query_params.get("currency")
    currency = (raw or request.session.get("finance_currency") or "EUR").upper()
    request.session["finance_currency"] = currency
    return currency


async def _dashboard_txn_list_context(range_params: dict, currency: str) -> dict:
    transactions, categories, txn_accounts = [], [], []
    try:
        transactions = await api.get(
            "/finance/transactions", params={"limit": 15, "currency": currency, **range_params}
        )
    except httpx.HTTPError:
        pass
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    try:
        txn_accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    return {
        "transactions": transactions,
        "categories_by_id": {c["id"]: c["name"] for c in categories},
        "accounts_by_id": {a["id"]: a["name"] for a in txn_accounts},
        "currency_symbols": await _currency_symbols(),
    }


async def _none() -> None:
    return None


async def _try_get(path: str, params: dict | None = None):
    """GET that returns None instead of raising, so one failing widget can't blank the page."""
    try:
        return await api.get(path, params=params)
    except httpx.HTTPError:
        return None


def _period_context(base_path: str, currency: str, range_params: dict) -> dict:
    """Template variables shared by the period/currency bar of the dashboard and insights pages."""
    is_custom = "from_date" in range_params
    return {
        "base_path": base_path,
        "is_custom": is_custom,
        "period": None if is_custom else range_params["period"],
        "custom_from": range_params.get("from_date"),
        "custom_to": range_params.get("to_date"),
        "range_qs": urlencode(range_params),
        "currency": currency,
    }


def _currency_context(accounts: list, currencies: list, currency: str) -> dict:
    currency_symbols = {c["code"]: c["symbol"] for c in currencies if c.get("symbol")}
    distinct_currencies = sorted({a["currency"] for a in accounts} | {"EUR"})
    account_currencies = distinct_currencies + ["GLOBAL"] if len(distinct_currencies) > 1 else distinct_currencies
    return {
        "accounts": accounts,
        "currencies": currencies,
        "currency_symbol": currency_symbols.get("EUR", "€ ") if currency == "GLOBAL" else currency_symbols.get(currency, currency + " "),
        "currency_symbols": currency_symbols,
        "account_currencies": account_currencies,
    }


def _budget_chart(budgets: list, tag_budgets: list | None = None) -> dict:
    chart = {
        b["category_name"]: {"spent": float(b["spent"]), "budget": float(b["limit_amount"])}
        for b in budgets
        if b.get("limit_amount") is not None and b.get("category_name")
    }
    for t in tag_budgets or []:
        chart[f'{t["tag_name"]} (tag)'] = {"spent": float(t["spent"]), "budget": float(t["limit_amount"])}
    return chart


_TOP_TAGS = 5


def _tagged_txns_link(tags: list[str], report: dict, currency: str) -> str:
    """The expense list behind a tag figure: the expenses carrying every one of `tags` in the range."""
    params = {
        "type": "expense", "tags": tags, "from_date": report.get("from_date"), "to_date": report.get("to_date"),
        "currency": currency,
    }
    return "/finance/transactions?" + urlencode({k: v for k, v in params.items() if v}, doseq=True)


def _tag_spend_items(by_tag: dict | None, currency: str) -> list[dict]:
    """Spend per tag (biggest first), each with the link to its expenses and its bar width."""
    by_tag = by_tag or {}
    items = by_tag.get("items", [])
    widest = max((float(i["total"]) for i in items), default=0) or 1
    return [
        {**i, "link": _tagged_txns_link([i["tag_name"]], by_tag, currency), "bar_pct": round(float(i["total"]) / widest * 100, 1)}
        for i in items
    ]


def _tag_pair_items(pairs: dict | None, currency: str) -> list[dict]:
    pairs = pairs or {}
    return [
        {**p, "link": _tagged_txns_link([p["tag_a"], p["tag_b"]], pairs, currency)}
        for p in pairs.get("items", [])
    ]


def _tag_overlap_matrix(tags: list[dict], pairs: list[dict]) -> list[dict]:
    """Rows of a tag-by-tag grid for the given (top) tags: each cell is the pair's shared
    expenses, shaded by how much the two overlap; the diagonal is the tag's own count."""
    by_pair = {}
    for p in pairs:
        by_pair[(p["tag_a_id"], p["tag_b_id"])] = by_pair[(p["tag_b_id"], p["tag_a_id"])] = p
    rows = []
    for row_tag in tags:
        cells = []
        for col_tag in tags:
            if row_tag["tag_id"] == col_tag["tag_id"]:
                cells.append({"self": True, "count": row_tag["transaction_count"]})
                continue
            pair = by_pair.get((row_tag["tag_id"], col_tag["tag_id"]))
            cells.append({
                "self": False,
                "count": pair["transaction_count"] if pair else 0,
                "overlap_pct": pair["overlap_pct"] if pair else 0,
                "link": pair["link"] if pair else None,
            })
        rows.append({"tag": row_tag, "cells": cells})
    return rows


@router.get("/", response_class=HTMLResponse)
async def finance_page(request: Request):
    range_params = _range_params(request)
    currency = _resolve_currency(request)
    report_params = {**range_params, "currency": currency}

    (
        accounts, categories, tags, currencies, spending, income, by_category, transactions, budgets, recurring,
        tag_budgets, by_tag, goals,
    ) = await asyncio.gather(
        _try_get("/finance/accounts", {"is_active": "true"}),
        _try_get("/finance/categories"),
        _try_get("/finance/tags"),
        _try_get("/finance/currencies"),
        _try_get("/finance/transactions/report", report_params),
        _try_get("/finance/transactions/income-report", report_params),
        _try_get("/finance/transactions/by-category", report_params),
        _try_get("/finance/transactions", {"type": "expense", "limit": 15, **report_params}),
        _try_get("/finance/budgets/status") if currency == "EUR" else _none(),  # budgets are EUR-scoped
        _try_get("/finance/recurring-transactions"),
        _try_get("/finance/budgets/tag-status") if currency == "EUR" else _none(),
        _try_get("/finance/transactions/by-tag", report_params),
        _try_get("/finance/goals"),
    )
    errors = [
        name
        for name, value in (
            ("spending", spending), ("income", income), ("by_category", by_category), ("transactions", transactions),
            *((("budgets", budgets),) if currency == "EUR" else ()),
        )
        if value is None
    ]
    accounts, categories, tags, currencies = accounts or [], categories or [], tags or [], currencies or []
    transactions, budgets, recurring = transactions or [], budgets or [], recurring or []
    # Tag budgets count in the Remaining card like category ones (a transaction is in exactly one).
    budgets = [*budgets, *(tag_budgets or [])]

    category_items = (by_category or {}).get("items", [])
    max_total = max((float(i["total"]) for i in category_items), default=1) or 1
    top_category = category_items[0] if category_items else None

    # Budget totals for the "remaining" summary card
    tracked_budgets = [b for b in budgets if b.get("limit_amount") is not None]
    total_budget = sum(float(b["limit_amount"]) for b in tracked_budgets) if tracked_budgets else None
    total_spent_budget = sum(float(b["spent"]) for b in tracked_budgets) if tracked_budgets else None
    total_remaining = (total_budget - total_spent_budget) if total_budget is not None else None

    # Query string for "drill down to transactions" links on the summary cards.
    resolved_from = (spending or {}).get("from_date") or (by_category or {}).get("from_date")
    resolved_to = (spending or {}).get("to_date") or (by_category or {}).get("to_date")
    txn_range_qs = urlencode(
        {k: v for k, v in {"from_date": resolved_from, "to_date": resolved_to, "currency": currency}.items() if v}
    )

    return templates.TemplateResponse(request, "finance.html", {
        **_period_context("/finance/", currency, range_params),
        **_currency_context(accounts, currencies, currency),
        "spending": spending,
        "income": income,
        "category_items": category_items,
        "tag_items": _tag_spend_items(by_tag, currency),
        "max_total": max_total,
        "top_category": top_category,
        "transactions": transactions,
        "budgets": budgets,
        "budgets_applicable": currency == "EUR",
        "total_remaining": total_remaining,
        "txn_range_qs": txn_range_qs,
        "errors": errors,
        "tags": tags,
        "categories": categories,
        "recurring": recurring,
        "accounts_by_id": {a["id"]: a["name"] for a in accounts},
        "categories_by_id": {c["id"]: c["name"] for c in categories},
        "goals": goals or [],
    })


@router.get("/goals", response_class=HTMLResponse)
async def goals_page(request: Request):
    """Every goal with its progress. Read-only in v0: goals and plans are entered through Claude."""
    show_all = request.query_params.get("status") == "all"
    goals = await _try_get("/finance/goals", {"status": "all"} if show_all else None)
    return templates.TemplateResponse(request, "finance_goals.html", {
        "goals": goals or [], "load_failed": goals is None, "show_all": show_all,
    })


def _loan_payments_link(loan: dict) -> str | None:
    """The transactions that pay the loan, by its category link or its merchant text; None when it has neither."""
    if loan.get("payment_category_id"):
        return f"/finance/transactions?category_id={loan['payment_category_id']}"
    if loan.get("payment_merchant_pattern"):
        return "/finance/transactions?" + urlencode({"search": loan["payment_merchant_pattern"]})
    return None


@router.get("/loans", response_class=HTMLResponse)
async def loans_page(request: Request):
    """Every loan with its computed balance, interest remaining, next payment and payoff date (read-only)."""
    show_closed = request.query_params.get("status") == "closed"
    loans = await _try_get("/finance/loans", {"status": "closed"} if show_closed else {"status": "active"})
    return templates.TemplateResponse(request, "finance_loans.html", {
        "loans": loans or [], "load_failed": loans is None, "show_closed": show_closed,
        "payment_links": {loan["id"]: _loan_payments_link(loan) for loan in loans or []},
    })


async def _tag_insights(request: Request, report_params: dict, group_by: str) -> dict:
    """Context for the "By tag" insights section: the tag picker plus, once tags are
    selected, the same spend breakdowns as the category charts scoped to those tags."""
    qp = request.query_params
    selected = [name.strip() for raw in qp.getlist("tags") for name in raw.split(",") if name.strip()]
    tags_mode = "any" if qp.get("tags_mode") == "any" else "all"
    available = await _try_get("/finance/tags") or []
    context: dict = {
        "tag_options": [t["name"] for t in available],
        "selected_tags": selected,
        "tags_mode": tags_mode,
        "tag_report": None,
        "tag_category_chart": {},
        "tag_time_spending": {},
        "tag_top": [],
    }
    if not selected:
        return context

    params = {**report_params, "tags": selected, "tags_mode": tags_mode}
    report, by_category, over_time, top = await asyncio.gather(
        _try_get("/finance/transactions/report", params),
        _try_get("/finance/transactions/by-category", params),
        _try_get("/finance/transactions/over-time", {**params, "group_by": group_by}),
        _try_get("/finance/transactions/top", {**params, "top_n": 10}),
    )
    context["tag_report"] = report
    context["tag_category_chart"] = {
        (i["category_name"] or "Uncategorized"): float(i["total"])
        for i in (by_category or {}).get("items", [])
    }
    context["tag_time_spending"] = {i["period"]: float(i["total"]) for i in (over_time or {}).get("items", [])}
    context["tag_top"] = (top or {}).get("transactions", [])
    return context


async def _top_tags_context(report_params: dict, currency: str, group_by: str) -> dict:
    """Context for the "Top tags" insights cards: the biggest tags, their spend over time
    and the tags that go together (pairs on the same expenses)."""
    by_tag, over_time, pairs = await asyncio.gather(
        _try_get("/finance/transactions/by-tag", report_params),
        _try_get(
            "/finance/transactions/by-tag/over-time", {**report_params, "group_by": group_by, "top_n": _TOP_TAGS}
        ),
        _try_get("/finance/transactions/tag-pairs", report_params),
    )
    tag_items = _tag_spend_items(by_tag, currency)
    pair_items = _tag_pair_items(pairs, currency)
    top = tag_items[:_TOP_TAGS]
    return {
        "top_tags": top,
        "tag_count": len(tag_items),
        "tag_spend": by_tag or {},
        "top_tags_chart": {"labels": [i["tag_name"] for i in top], "values": [float(i["total"]) for i in top]},
        "top_tags_over_time": {
            "periods": (over_time or {}).get("periods", []),
            "series": [
                {"name": s["tag_name"], "points": [float(p["total"]) for p in s["points"]]}
                for s in (over_time or {}).get("series", [])
            ],
        },
        "tag_pairs": pair_items[:_TOP_TAGS],
        "tag_pair_count": len(pair_items),
        "tag_matrix": _tag_overlap_matrix(top, pair_items) if len(top) > 1 and pair_items else [],
    }


@router.get("/insights/tags", response_class=HTMLResponse)
async def finance_tag_insights_page(request: Request):
    """Every tag's spend and every pair of tags that go together, for the range."""
    range_params = _range_params(request)
    currency = _resolve_currency(request)
    report_params = {**range_params, "currency": currency}
    accounts, currencies, by_tag, pairs = await asyncio.gather(
        _try_get("/finance/accounts", {"is_active": "true"}),
        _try_get("/finance/currencies"),
        _try_get("/finance/transactions/by-tag", report_params),
        _try_get("/finance/transactions/tag-pairs", report_params),
    )
    return templates.TemplateResponse(request, "finance_insights_tags.html", {
        **_period_context("/finance/insights/tags", currency, range_params),
        **_currency_context(accounts or [], currencies or [], currency),
        "tag_items": _tag_spend_items(by_tag, currency),
        "tag_spend": by_tag or {},
        "tag_pairs": _tag_pair_items(pairs, currency),
    })


@router.get("/insights", response_class=HTMLResponse)
async def finance_insights_page(request: Request):
    range_params = _range_params(request)
    currency = _resolve_currency(request)
    report_params = {**range_params, "currency": currency}

    # The spending report resolves the concrete dates of a named period, which decides
    # whether the time charts group by day or by month, so it has to come first.
    spending = await _try_get("/finance/transactions/report", report_params)
    resolved_from = (spending or {}).get("from_date")
    resolved_to = (spending or {}).get("to_date")
    group_by_month = False
    if resolved_from and resolved_to:
        span_days = (date.fromisoformat(resolved_to) - date.fromisoformat(resolved_from)).days + 1
        group_by_month = span_days > _MONTH_GROUPING_THRESHOLD_DAYS
    group_by = "month" if group_by_month else "day"

    # Net worth is a running-balance trend independent of the selected range: always
    # the trailing 12 months so it reads as a trend, not one cycle's start/end balance.
    net_worth_from = (local_today() - timedelta(days=365)).isoformat()

    # Over-time, by-account and income-vs-expense are server-side SQL aggregates (not a
    # capped raw-transaction fetch) so wide ranges don't silently drop their oldest buckets.
    (
        accounts, currencies, by_category, over_time, by_account, income_vs_expense, net_worth, budgets,
        tag_budgets,
    ) = await asyncio.gather(
        _try_get("/finance/accounts", {"is_active": "true"}),
        _try_get("/finance/currencies"),
        _try_get("/finance/transactions/by-category", report_params),
        _try_get("/finance/transactions/over-time", {**report_params, "group_by": group_by}),
        _try_get("/finance/transactions/by-account", report_params),
        _try_get("/finance/transactions/income-vs-expense-over-time", {**report_params, "group_by": group_by}),
        _try_get(
            "/finance/transactions/net-worth",
            {"currency": currency, "group_by": "month", "from_date": net_worth_from},
        ),
        _try_get("/finance/budgets/status") if currency == "EUR" else _none(),  # budgets are EUR-scoped
        _try_get("/finance/budgets/tag-status") if currency == "EUR" else _none(),
    )

    tag_section, top_tags = await asyncio.gather(
        _tag_insights(request, report_params, group_by),
        _top_tags_context(report_params, currency, group_by),
    )

    return templates.TemplateResponse(request, "finance_insights.html", {
        **_period_context("/finance/insights", currency, range_params),
        **tag_section,
        **top_tags,
        **_currency_context(accounts or [], currencies or [], currency),
        "time_label": "Month" if group_by_month else "Day",
        "category_chart": {
            (i["category_name"] or "Uncategorized"): float(i["total"])
            for i in (by_category or {}).get("items", [])
        },
        "time_spending": {i["period"]: float(i["total"]) for i in (over_time or {}).get("items", [])},
        "account_chart": {
            (i["account_name"] or "Unknown"): float(i["total"])
            for i in (by_account or {}).get("items", [])
        },
        "income_expense_chart": {
            i["period"]: {"income": float(i["income"]), "expense": float(i["expense"])}
            for i in (income_vs_expense or {}).get("items", [])
        },
        "net_worth_chart": {i["period"]: float(i["total"]) for i in (net_worth or {}).get("items", [])},
        "budget_chart": _budget_chart(budgets or [], tag_budgets or []),
    })


def _parse_tags_field(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [t.strip() for t in raw.split(",") if t.strip()]


@router.get("/trip-tags")
async def trip_tags_for_day(date: str):
    """The trip tags a new expense on `date` is offered, for the transaction form."""
    try:
        return await api.get("/travel/trip-tags", params={"day": date})
    except httpx.HTTPError:
        return {"names": []}


@router.post("/transactions", response_class=HTMLResponse)
async def create_transaction(
    request: Request,
    amount: Annotated[str, Form()],
    date: Annotated[str, Form()],
    type: Annotated[str, Form()],
    account_id: Annotated[str, Form()],
    category_id: Annotated[Optional[str], Form()] = None,
    merchant: Annotated[Optional[str], Form()] = None,
    description: Annotated[Optional[str], Form()] = None,
    tags: Annotated[Optional[str], Form()] = None,
    counterpart_account_id: Annotated[Optional[str], Form()] = None,
    trip_tags: Annotated[Optional[str], Form()] = None,
):
    range_params = _range_params(request)
    currency = _resolve_currency(request)
    payload: dict = {
        "amount": amount,
        "date": f"{date}T00:00:00",
        "type": type,
        "account_id": int(account_id),
        "tags": _parse_tags_field(tags),
        # The suggested trip tags, shown ticked on a trip day; the form sends 0 when the user unticks them.
        "trip_tags": trip_tags != "0",
    }
    if category_id:
        payload["category_id"] = int(category_id)
    if merchant:
        payload["merchant"] = merchant
    if description:
        payload["description"] = description
    if counterpart_account_id:
        payload["counterpart_account_id"] = int(counterpart_account_id)

    try:
        await api.post("/finance/transactions", json=payload)
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Failed to create transaction.</p>', status_code=422)

    context = await _dashboard_txn_list_context(range_params, currency)
    return templates.TemplateResponse(request, "_finance_transactions.html", context)


@router.patch("/transactions/{transaction_id}", response_class=HTMLResponse)
async def update_transaction(
    transaction_id: int,
    request: Request,
    amount: Annotated[str, Form()],
    date: Annotated[str, Form()],
    type: Annotated[str, Form()],
    account_id: Annotated[str, Form()],
    category_id: Annotated[Optional[str], Form()] = None,
    merchant: Annotated[Optional[str], Form()] = None,
    description: Annotated[Optional[str], Form()] = None,
    tags: Annotated[Optional[str], Form()] = None,
    note: Annotated[Optional[str], Form()] = None,
    counterpart_account_id: Annotated[Optional[str], Form()] = None,
):
    # Every editable field is sent on every save (not just changed ones) so clearing a
    # field (e.g. removing a merchant) actually clears it rather than leaving it untouched.
    payload: dict = {
        "amount": amount,
        "date": f"{date}T00:00:00",
        "type": type,
        "account_id": int(account_id),
        "category_id": int(category_id) if category_id else None,
        "merchant": merchant or None,
        "description": description or None,
        "tags": _parse_tags_field(tags),
        "note": note or None,
        "counterpart_account_id": int(counterpart_account_id) if counterpart_account_id else None,
    }

    try:
        await api.patch(f"/finance/transactions/{transaction_id}", json=payload)
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Failed to update transaction.</p>', status_code=422)

    if "offset" in request.query_params:
        filters, offset = _parse_txn_query(request)
        context = await _txn_list_context(filters, offset)
        return templates.TemplateResponse(request, "_finance_transactions_list.html", context)

    range_params = _range_params(request)
    currency = _resolve_currency(request)
    context = await _dashboard_txn_list_context(range_params, currency)
    return templates.TemplateResponse(request, "_finance_transactions.html", context)


@router.delete("/transactions/{transaction_id}", response_class=Response)
async def delete_transaction(transaction_id: int, request: Request):
    try:
        await api.delete(f"/finance/transactions/{transaction_id}")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Failed to delete transaction.</p>', status_code=422)

    if "offset" in request.query_params:
        filters, offset = _parse_txn_query(request)
        context = await _txn_list_context(filters, offset)
        return templates.TemplateResponse(request, "_finance_transactions_list.html", context)

    range_params = _range_params(request)
    currency = _resolve_currency(request)
    context = await _dashboard_txn_list_context(range_params, currency)
    return templates.TemplateResponse(request, "_finance_transactions.html", context)


async def _accounts_by_id() -> dict:
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        accounts = []
    return {a["id"]: a for a in accounts}


def _shape_candidates(candidates: list[dict], accounts_by_id: dict) -> list[dict]:
    return [
        {
            "id": c["id"],
            "account_name": accounts_by_id.get(c["account_id"], {}).get("name", "?"),
            "date": c["date"],
            "description": c.get("description") or c.get("merchant") or c.get("bank_description"),
            "amount": c.get("amount"),
            "currency": c.get("currency"),
            "amount_eur": c.get("amount_eur"),
            "type": c.get("type"),
            "bank_description": c.get("bank_description"),
            "merchant": c.get("merchant"),
            "note": c.get("note"),
            "source": c.get("source"),
            "plan_original_amount": c.get("plan_original_amount"),
        }
        for c in candidates
    ]


@router.get("/transactions/{transaction_id}/transfer-candidates", response_class=Response)
async def transfer_candidates(transaction_id: int):
    """Other accounts' unmatched transfer legs that could be this transaction's missing
    counterpart -- see TransactionRepository.get_transfer_match_candidates. Returned as
    plain JSON (not a template fragment) since the modal renders rows client-side.

    Also reports can_auto_mirror: true when this transaction's counterpart_account_id
    already points at an account with auto_mirror_transfers enabled and no counterpart
    has been confirmed yet -- lets the modal offer one-click auto-creation instead of
    requiring the user to find a real candidate (see auto_mirror_transfer below).
    """
    try:
        candidates = await api.get(f"/finance/transactions/{transaction_id}/transfer-candidates")
    except httpx.HTTPError:
        candidates = []
    accounts_by_id = await _accounts_by_id()

    can_auto_mirror = False
    try:
        transaction = await api.get(f"/finance/transactions/{transaction_id}")
        counterpart_account = accounts_by_id.get(transaction.get("counterpart_account_id"))
        can_auto_mirror = bool(
            transaction.get("type") == "transfer"
            and transaction.get("counterpart_transaction_id") is None
            and counterpart_account is not None
            and counterpart_account.get("auto_mirror_transfers")
        )
    except httpx.HTTPError:
        pass

    return JSONResponse({
        "candidates": _shape_candidates(candidates, accounts_by_id),
        "can_auto_mirror": can_auto_mirror,
    })


@router.get("/transactions/{transaction_id}/search-link-candidates", response_class=Response)
async def search_link_candidates(transaction_id: int, q: str = ""):
    """Free-text search across every other transaction, for manually picking a
    transfer counterpart the automated candidate search (see transfer_candidates)
    didn't surface. link_transfer still re-validates the chosen pair server-side --
    this only widens what the user can search for.
    """
    if not q.strip():
        return JSONResponse({"candidates": []})
    try:
        candidates = await api.get(
            f"/finance/transactions/{transaction_id}/search-link-candidates", params={"q": q.strip()}
        )
    except httpx.HTTPError:
        candidates = []
    accounts_by_id = await _accounts_by_id()

    return JSONResponse({"candidates": _shape_candidates(candidates, accounts_by_id)})


@router.post("/transactions/{transaction_id}/link-transfer", response_class=Response)
async def link_transfer(transaction_id: int, request: Request):
    body = await request.json()
    try:
        await api.post(
            f"/finance/transactions/{transaction_id}/link-transfer",
            json={"counterpart_transaction_id": int(body["counterpart_transaction_id"])},
        )
    except httpx.HTTPStatusError as exc:
        try:
            detail = exc.response.json().get("detail") or "Failed to link transfer."
        except ValueError:
            detail = "Failed to link transfer."
        return HTMLResponse(detail, status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to link transfer.", status_code=422)
    return Response(status_code=200)


@router.get("/transactions/{transaction_id}/related", response_class=Response)
async def related_transaction(transaction_id: int):
    """The confirmed transfer counterpart of this transaction, if any -- see
    TransactionRepository.get_related. Returned as plain JSON (not a template
    fragment) since the modal renders it client-side, same as transfer_candidates.
    """
    try:
        related = await api.get(f"/finance/transactions/{transaction_id}/related")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return JSONResponse({"transaction": None}, status_code=404)
        return JSONResponse({"transaction": None}, status_code=422)
    except httpx.HTTPError:
        return JSONResponse({"transaction": None}, status_code=422)
    if related is None:
        return JSONResponse({"transaction": None})
    accounts_by_id = await _accounts_by_id()
    account = accounts_by_id.get(related.get("account_id"), {})
    return JSONResponse({"transaction": {**related, "account_name": account.get("name", "?")}})


@router.post("/transactions/{transaction_id}/auto-mirror-transfer", response_class=Response)
async def auto_mirror_transfer(transaction_id: int):
    try:
        await api.post(f"/finance/transactions/{transaction_id}/auto-mirror-transfer")
    except httpx.HTTPStatusError as exc:
        try:
            detail = exc.response.json().get("detail") or "Failed to auto-create counterpart."
        except ValueError:
            detail = "Failed to auto-create counterpart."
        return HTMLResponse(detail, status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to auto-create counterpart.", status_code=422)
    return Response(status_code=200)


@router.get("/transactions", response_class=HTMLResponse)
async def transactions_page(request: Request):
    filters, offset = _parse_txn_query(request)
    context = await _txn_list_context(filters, offset)
    # ?open=<id> (from a travel stay/leg) opens that transaction's edit modal on load.
    open_id = request.query_params.get("open", "")
    # ?bulk_add_tags=a,b (an import rule's "Apply to past transactions") opens bulk edit with those tags to add.
    context["bulk_add_tags"] = _parse_tags_field(request.query_params.get("bulk_add_tags"))
    context["open_txn"] = None
    if open_id.isdigit():
        try:
            context["open_txn"] = await api.get(f"/finance/transactions/{open_id}")
        except httpx.HTTPError:
            pass
    return templates.TemplateResponse(request, "finance_transactions.html", context)


@router.get("/transactions/list", response_class=HTMLResponse)
async def transactions_list_fragment(request: Request):
    filters, offset = _parse_txn_query(request)
    context = await _txn_list_context(filters, offset)
    return templates.TemplateResponse(request, "_finance_transactions_list.html", context)


def _bulk_edit_filters(filters_qs: str) -> tuple[dict, str]:
    """The transactions page's filter string as a bulk-edit filter body, plus the same
    string without paging or sort for the "See all" link."""
    filters, _ = _parse_txn_params(QueryParams(filters_qs))
    filters.pop("sort", None)
    body = {k: v for k, v in filters.items() if v}
    link_params = [(k, v) for k, v in QueryParams(filters_qs).multi_items() if k not in ("offset", "sort")]
    return body, urlencode(link_params)


@router.post("/transactions/bulk-edit/preview", response_class=HTMLResponse)
async def bulk_edit_preview(request: Request):
    body = await request.json()
    filters, link_qs = _bulk_edit_filters(body.get("filters_qs", ""))
    try:
        preview = await api.post(
            "/finance/transactions/bulk-edit/preview", json={"filters": filters, "changes": body.get("changes", {})}
        )
    except httpx.HTTPStatusError as exc:
        return HTMLResponse(html.escape(error_detail(exc, "Could not preview the bulk edit.")), status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Could not preview the bulk edit.", status_code=422)
    categories = await safe_get("/finance/categories", default=[]) or []
    accounts = await safe_get("/finance/accounts", default=[]) or []
    return templates.TemplateResponse(request, "_finance_bulk_edit_preview.html", {
        "preview": preview,
        "changes": body.get("changes", {}),
        "see_all_url": "/finance/transactions" + (f"?{link_qs}" if link_qs else ""),
        "currency_symbols": await _currency_symbols(),
        "categories_by_id": {c["id"]: c["name"] for c in categories},
        "accounts_by_id": {a["id"]: a["name"] for a in accounts},
    })


@router.post("/transactions/bulk-edit")
async def bulk_edit_apply(request: Request):
    body = await request.json()
    return await forward(
        api.post("/finance/transactions/bulk-edit", json={
            "transaction_ids": body.get("transaction_ids", []), "changes": body.get("changes", {}),
        }),
        "Could not apply the bulk edit.",
    )


@router.post("/transactions/bulk-edit/revert")
async def bulk_edit_revert(request: Request):
    body = await request.json()
    return await forward(
        api.post("/finance/transactions/bulk-edit/revert", json={"items": body.get("items", [])}),
        "Could not undo the bulk edit.",
    )


# --- Data coverage ---

def _month_range(start: date, end: date) -> list[str]:
    """Every "YYYY-MM" month from start's month through end's month, inclusive."""
    months = []
    cursor = date(start.year, start.month, 1)
    end_marker = date(end.year, end.month, 1)
    while cursor <= end_marker:
        months.append(cursor.strftime("%Y-%m"))
        cursor = date(cursor.year + 1, 1, 1) if cursor.month == 12 else date(cursor.year, cursor.month + 1, 1)
    return months


@router.get("/coverage", response_class=HTMLResponse)
async def coverage_page(request: Request):
    accounts = []
    try:
        accounts = await api.get("/finance/accounts", params={"is_active": "true"})
    except httpx.HTTPError:
        pass

    today = local_today()
    earliest_overall = today
    account_rows = []
    for account in accounts:
        try:
            coverage = await api.get(
                "/finance/transactions/coverage",
                params={"account_id": account["id"], "group_by": "month"},
            )
        except httpx.HTTPError:
            coverage = None
        account_from = date.fromisoformat(coverage["from_date"]) if coverage else today
        earliest_overall = min(earliest_overall, account_from)

        last_transaction = None
        days_since_last = None
        try:
            latest = await api.get(
                "/finance/transactions",
                params={"account_id": account["id"], "limit": 1, "sort": "date_desc"},
            )
            if latest:
                last_transaction = latest[0]
                last_date = date.fromisoformat(last_transaction["date"][:10])
                days_since_last = (today - last_date).days
        except httpx.HTTPError:
            pass

        account_rows.append({
            "id": account["id"],
            "name": account["name"],
            "from_period": account_from.strftime("%Y-%m"),
            "counts_by_period": {i["period"]: i for i in (coverage or {}).get("items", [])},
            "last_transaction": last_transaction,
            "days_since_last": days_since_last,
        })

    months = _month_range(earliest_overall, today)
    for row in account_rows:
        row["cells"] = [
            {
                "period": period,
                "count": (row["counts_by_period"].get(period) or {}).get("count", 0),
                "unmatched_transfer_count": (row["counts_by_period"].get(period) or {}).get(
                    "unmatched_transfer_count", 0
                ),
                "unmatched_transfer_accounts": (row["counts_by_period"].get(period) or {}).get(
                    "unmatched_transfer_accounts", []
                ),
                "before_start": period < row["from_period"],
            }
            for period in months
        ]

    return templates.TemplateResponse(
        request, "finance_coverage.html", {"accounts": account_rows, "months": months}
    )


@router.get("/coverage/days", response_class=HTMLResponse)
async def coverage_days_fragment(request: Request):
    qp = request.query_params
    account_id = qp.get("account_id")
    month = qp.get("month") or ""
    days = []
    if account_id and month:
        year, mon = (int(p) for p in month.split("-"))
        start = date(year, mon, 1)
        end = (date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)) - timedelta(days=1)
        try:
            coverage = await api.get(
                "/finance/transactions/coverage",
                params={
                    "account_id": account_id,
                    "group_by": "day",
                    "from_date": start.isoformat(),
                    "to_date": end.isoformat(),
                },
            )
        except httpx.HTTPError:
            coverage = None
        counts_by_day = {i["period"]: i for i in (coverage or {}).get("items", [])}
        cursor = start
        while cursor <= end:
            item = counts_by_day.get(cursor.isoformat())
            days.append({
                "date": cursor.isoformat(),
                "day": cursor.day,
                "count": item["count"] if item else 0,
                "unmatched_transfer_count": item["unmatched_transfer_count"] if item else 0,
                "unmatched_transfer_accounts": item.get("unmatched_transfer_accounts", []) if item else [],
            })
            cursor += timedelta(days=1)

    return templates.TemplateResponse(
        request,
        "_finance_coverage_days.html",
        {"days": days, "account_id": account_id, "month": month},
    )


# --- Accounts ---

@router.get("/accounts", response_class=HTMLResponse)
async def accounts_page(request: Request):
    accounts, currencies = [], []
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    try:
        currencies = await api.get("/finance/currencies")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(
        request, "finance_accounts.html", {"accounts": accounts, "currencies": currencies}
    )


@router.post("/accounts", response_class=HTMLResponse)
async def create_account(
    request: Request,
    name: Annotated[str, Form()],
    type: Annotated[str, Form()],
    currency: Annotated[str, Form()] = "EUR",
    institution: Annotated[Optional[str], Form()] = None,
    credit_limit: Annotated[Optional[str], Form()] = None,
):
    payload: dict = {"name": name, "type": type, "currency": currency}
    if institution:
        payload["institution"] = institution
    if credit_limit:
        payload["credit_limit"] = credit_limit
    try:
        await api.post("/finance/accounts", json=payload)
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to create account.</p>', status_code=422)

    accounts = []
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(request, "_finance_accounts.html", {"accounts": accounts})


async def _account_edit_context(account_id: int, error: Optional[str] = None) -> dict:
    account, currencies = None, []
    try:
        account = await api.get(f"/finance/accounts/{account_id}")
    except httpx.HTTPError:
        pass
    try:
        currencies = await api.get("/finance/currencies")
    except httpx.HTTPError:
        pass
    return {"account": account, "currencies": currencies, "error": error}


@router.get("/accounts/{account_id}/edit", response_class=HTMLResponse)
async def edit_account_page(account_id: int, request: Request):
    context = await _account_edit_context(account_id)
    if context["account"] is None:
        return HTMLResponse("Account not found.", status_code=404)
    return templates.TemplateResponse(request, "finance_account_edit.html", context)


@router.post("/accounts/{account_id}/edit", response_class=HTMLResponse)
async def update_account(
    account_id: int,
    request: Request,
    name: Annotated[str, Form()],
    type: Annotated[str, Form()],
    currency: Annotated[str, Form()],
    institution: Annotated[Optional[str], Form()] = None,
    credit_limit: Annotated[Optional[str], Form()] = None,
    opening_balance: Annotated[Optional[str], Form()] = None,
    opening_balance_date: Annotated[Optional[str], Form()] = None,
    is_active: Annotated[bool, Form()] = False,
    auto_mirror_transfers: Annotated[bool, Form()] = False,
):
    payload: dict = {
        "name": name,
        "type": type,
        "currency": currency,
        "institution": institution or None,
        "credit_limit": credit_limit or None,
        "opening_balance": opening_balance or None,
        "opening_balance_date": opening_balance_date or None,
        "is_active": is_active,
        "auto_mirror_transfers": auto_mirror_transfers,
    }
    try:
        await api.patch(f"/finance/accounts/{account_id}", json=payload)
    except httpx.HTTPError:
        context = await _account_edit_context(account_id, error="Failed to save account.")
        return templates.TemplateResponse(request, "finance_account_edit.html", context)

    return RedirectResponse(url="/finance/accounts", status_code=303)


@router.delete("/accounts/{account_id}", response_class=HTMLResponse)
async def delete_account(account_id: int, request: Request):
    try:
        await api.delete(f"/finance/accounts/{account_id}")
    except httpx.HTTPStatusError as exc:
        try:
            detail = exc.response.json().get("detail") or "Failed to delete account."
        except ValueError:
            detail = "Failed to delete account."
        return HTMLResponse(f'<p class="text-[#E24B4A] text-sm">{detail}</p>', status_code=422)
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to delete account.</p>', status_code=422)

    accounts = []
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(request, "_finance_accounts.html", {"accounts": accounts})


# --- Categories ---

@router.post("/categories", response_class=HTMLResponse)
async def create_category(
    request: Request,
    name: Annotated[str, Form()],
):
    try:
        await api.post("/finance/categories", json={"name": name})
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to create category.</p>', status_code=422)

    categories = []
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(request, "_finance_categories.html", {"categories": categories})


@router.delete("/categories/{category_id}", response_class=HTMLResponse)
async def delete_category(category_id: int, request: Request):
    try:
        await api.delete(f"/finance/categories/{category_id}")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to delete category.</p>', status_code=422)

    categories = []
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(request, "_finance_categories.html", {"categories": categories})


# --- Tags ---

@router.get("/tags/names")
async def tag_names():
    """All tag names, so the tag inputs and the tag filter can pick up tags created since page load."""
    tags = await _try_get("/finance/tags") or []
    return JSONResponse(sorted((t["name"] for t in tags), key=str.lower))


@router.get("/tags/budgeted")
async def budgeted_tag_names():
    """Names of the tags that currently have a budget, for the tag input's overlap warning."""
    targets = await _try_get("/finance/budgets/targets") or []
    budgeted_ids = {t["tag_id"] for t in targets if t.get("tag_id") is not None}
    if not budgeted_ids:
        return JSONResponse([])
    tags = await _try_get("/finance/tags") or []
    return JSONResponse(sorted(t["name"] for t in tags if t["id"] in budgeted_ids))


@router.post("/tags", response_class=HTMLResponse)
async def create_tag(
    request: Request,
    name: Annotated[str, Form()],
):
    try:
        await api.post("/finance/tags", json={"name": name})
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to create tag.</p>', status_code=422)

    tags = []
    try:
        tags = await api.get("/finance/tags")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(request, "_finance_tags.html", {"tags": tags})


@router.delete("/tags/{tag_id}", response_class=HTMLResponse)
async def delete_tag(tag_id: int, request: Request):
    try:
        await api.delete(f"/finance/tags/{tag_id}")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to delete tag.</p>', status_code=422)

    tags = []
    try:
        tags = await api.get("/finance/tags")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(request, "_finance_tags.html", {"tags": tags})


# --- Currencies ---

@router.post("/currencies", response_class=HTMLResponse)
async def create_currency(
    request: Request,
    code: Annotated[str, Form()],
    symbol: Annotated[str, Form()] = "",
    name: Annotated[str, Form()] = "",
):
    try:
        await api.post(
            "/finance/currencies",
            json={"code": code, "symbol": symbol or None, "name": name or None},
        )
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to create currency.</p>', status_code=422)

    currencies = []
    try:
        currencies = await api.get("/finance/currencies")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(request, "_finance_currencies.html", {"currencies": currencies})


@router.delete("/currencies/{code}", response_class=HTMLResponse)
async def delete_currency(code: str, request: Request):
    try:
        await api.delete(f"/finance/currencies/{code}")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to delete currency.</p>', status_code=422)

    currencies = []
    try:
        currencies = await api.get("/finance/currencies")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(request, "_finance_currencies.html", {"currencies": currencies})


# --- Budgets ---

_BUDGET_HISTORY_CYCLES = 6


def _format_cycle_range(period: dict | None) -> str | None:
    if not period:
        return None
    start, end = date.fromisoformat(period["from_date"]), date.fromisoformat(period["to_date"])
    return f"{start:%-d %b} – {end:%-d %b %Y}"


def _shift_year_month(year_month: str, delta: int) -> str:
    try:
        year, month = (int(part) for part in year_month.split("-", 1))
        index = year * 12 + (month - 1) + delta
    except ValueError:
        return year_month
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


async def _budget_targets_context() -> dict:
    categories, targets, currencies = [], [], []
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    try:
        targets = await api.get("/finance/budgets/targets")
    except httpx.HTTPError:
        pass
    try:
        currencies = await api.get("/finance/currencies")
    except httpx.HTTPError:
        pass
    averages = []
    try:
        averages = await api.get("/finance/budgets/averages")
    except httpx.HTTPError:
        pass
    tags, tag_status = [], []
    try:
        tags = await api.get("/finance/tags")
    except httpx.HTTPError:
        pass
    try:
        tag_status = await api.get("/finance/budgets/tag-status")
    except httpx.HTTPError:
        pass
    targets_by_category = {t["category_id"]: t["amount"] for t in targets if t.get("category_id") is not None}
    targets_by_tag = {t["tag_id"]: t["amount"] for t in targets if t.get("tag_id") is not None}
    overlap_by_tag = {t["tag_id"]: t["overlap_count"] for t in tag_status if t.get("overlap_count")}
    averages_by_category = {a["category_id"]: a["average"] for a in averages}
    currency_symbols = {c["code"]: c["symbol"] for c in currencies if c.get("symbol")}
    return {
        "categories": categories,
        "targets_by_category": targets_by_category,
        "tags": tags,
        "targets_by_tag": targets_by_tag,
        "overlap_by_tag": overlap_by_tag,
        "averages_by_category": averages_by_category,
        "currency_symbol": currency_symbols.get("EUR", "€"),
    }


@router.get("/budgets", response_class=HTMLResponse)
async def budgets_page(request: Request):
    context = await _budget_targets_context()
    return templates.TemplateResponse(request, "finance_budgets.html", context)


@router.get("/budgets/overview", response_class=HTMLResponse)
async def budgets_overview_page(request: Request, year_month: Optional[str] = None):
    try:
        current_period = await api.get("/finance/budgets/current-period")
        current_year_month = current_period["year_month"]
    except httpx.HTTPError:
        current_period = None
        current_year_month = local_today().strftime("%Y-%m")
    year_month = year_month or current_year_month
    period = current_period if year_month == current_year_month else None
    if period is None:
        try:
            period = await api.get("/finance/budgets/current-period", params={"year_month": year_month})
        except httpx.HTTPError:
            pass
    status_params = {"year_month": year_month}
    budget_status = []
    try:
        budget_status = await api.get("/finance/budgets/status", params=status_params)
    except httpx.HTTPError:
        pass
    tag_status = []
    try:
        tag_status = await api.get("/finance/budgets/tag-status", params=status_params)
    except httpx.HTTPError:
        pass
    currency_symbol = "€"
    try:
        currencies = await api.get("/finance/currencies")
        currency_symbol = next((c["symbol"] for c in currencies if c["code"] == "EUR" and c.get("symbol")), "€")
    except httpx.HTTPError:
        pass
    averages_by_category = {}
    averages_available = True
    try:
        averages = await api.get("/finance/budgets/averages")
        averages_by_category = {a["category_id"]: float(a["average"]) for a in averages}
    except httpx.HTTPError:
        averages_available = False
    rows = sorted(
        (
            {
                "category_name": b["category_name"],
                "average": averages_by_category.get(b["category_id"], 0.0),
                "limit": float(b["limit_amount"]),
                "spent": float(b["spent"]),
                "remaining": float(b["limit_amount"]) - float(b["spent"]),
            }
            for b in budget_status
        ),
        key=lambda r: r["remaining"],
    )
    tag_rows = sorted(
        (
            {
                "category_name": t["tag_name"],
                "limit": float(t["limit_amount"]),
                "spent": float(t["spent"]),
                "remaining": float(t["limit_amount"]) - float(t["spent"]),
                "overlap_count": t.get("overlap_count", 0),
            }
            for t in tag_status
        ),
        key=lambda r: r["remaining"],
    )
    total_limit = sum(r["limit"] for r in rows) + sum(r["limit"] for r in tag_rows)
    total_spent = sum(r["spent"] for r in rows) + sum(r["spent"] for r in tag_rows)
    return templates.TemplateResponse(request, "finance_budgets_overview.html", {
        "rows": rows,
        "tag_rows": tag_rows,
        "averages_available": averages_available,
        "average_chart": {
            "labels": [r["category_name"] for r in rows],
            "spent": [r["spent"] for r in rows],
            "budget": [r["limit"] for r in rows],
            "average": [r["average"] for r in rows],
        },
        "total_limit": total_limit,
        "total_spent": total_spent,
        "total_remaining": total_limit - total_spent,
        "year_month": year_month,
        "period_range": _format_cycle_range(period),
        "prev_year_month": _shift_year_month(year_month, -1),
        "next_year_month": _shift_year_month(year_month, 1),
        "is_current": year_month == current_year_month,
        "currency_symbol": currency_symbol,
    })


def _history_rows(cycles: list[dict], names: dict[int, str], key: str) -> list[dict]:
    """One row per budgeted category (or tag) with a cell per cycle, flagging limits that changed."""
    rows = []
    for subject_id, name in sorted(names.items(), key=lambda kv: kv[1].lower()):
        cells = []
        for index, cycle in enumerate(cycles):
            item = cycle[key].get(subject_id)
            older = cycles[index + 1][key].get(subject_id) if index + 1 < len(cycles) else None
            limit = float(item["limit_amount"]) if item else None
            older_limit = float(older["limit_amount"]) if older else None
            cells.append({
                "limit": limit,
                "spent": float(item["spent"]) if item else None,
                "changed": limit is not None and older_limit is not None and limit != older_limit,
            })
        rows.append({"category_name": name, "cells": cells})
    return rows


@router.get("/budgets/history", response_class=HTMLResponse)
async def budgets_history_page(request: Request):
    history = []
    try:
        history = await api.get("/finance/budgets/history", params={"cycles": _BUDGET_HISTORY_CYCLES})
    except httpx.HTTPError:
        pass
    currency_symbol = "€"
    try:
        currencies = await api.get("/finance/currencies")
        currency_symbol = next((c["symbol"] for c in currencies if c["code"] == "EUR" and c.get("symbol")), "€")
    except httpx.HTTPError:
        pass

    cycles = [
        {
            "year_month": cycle["year_month"],
            "range": _format_cycle_range(cycle),
            "items": {i["category_id"]: i for i in cycle["items"]},
            "tag_items": {i["tag_id"]: i for i in cycle.get("tag_items", [])},
            "total_limit": sum(float(i["limit_amount"]) for i in [*cycle["items"], *cycle.get("tag_items", [])]),
            "total_spent": sum(float(i["spent"]) for i in [*cycle["items"], *cycle.get("tag_items", [])]),
        }
        for cycle in history
    ]
    names = {i["category_id"]: i["category_name"] for cycle in history for i in cycle["items"]}
    tag_names = {i["tag_id"]: i["tag_name"] for cycle in history for i in cycle.get("tag_items", [])}
    rows = _history_rows(cycles, names, "items")
    tag_rows = _history_rows(cycles, tag_names, "tag_items")

    chronological = list(reversed(cycles))
    return templates.TemplateResponse(request, "finance_budgets_history.html", {
        "cycles": cycles,
        "rows": rows,
        "tag_rows": tag_rows,
        "currency_symbol": currency_symbol,
        "trend_chart": {
            "labels": [c["year_month"] for c in chronological],
            "budget": [c["total_limit"] for c in chronological],
            "spent": [c["total_spent"] for c in chronological],
        },
    })


@router.put("/budgets/targets", response_class=HTMLResponse)
async def set_budget_targets(request: Request):
    try:
        body = await request.json()
        items = body["targets"]
    except (ValueError, KeyError, TypeError):
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Invalid payload.</p>', status_code=422)

    payload: dict = {"targets": items}
    if body.get("tag_targets"):
        payload["tag_targets"] = body["tag_targets"]
    try:
        await api.put("/finance/budgets/targets", json=payload)
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to save budgets.</p>', status_code=422)

    context = await _budget_targets_context()
    return templates.TemplateResponse(request, "_finance_budgets_targets.html", context)


# --- Settings ---

@router.get("/settings")
async def finance_settings_page():
    """The cycle start day moved to the settings page."""
    return RedirectResponse("/settings#finance", status_code=302)


# --- Recurring transactions ---

@router.post("/recurring", response_class=HTMLResponse)
async def create_recurring(
    request: Request,
    merchant: Annotated[str, Form()],
    amount: Annotated[str, Form()],
    type: Annotated[str, Form()],
    account_id: Annotated[str, Form()],
    recurrence_freq: Annotated[str, Form()],
    category_id: Annotated[Optional[str], Form()] = None,
    currency: Annotated[str, Form()] = "EUR",
    stop_date: Annotated[Optional[str], Form()] = None,
):
    recurrence_rule = recurrence_freq
    if stop_date:
        recurrence_rule += f";UNTIL={stop_date.replace('-', '')}"
    payload: dict = {
        "merchant": merchant,
        "amount": amount,
        "type": type,
        "account_id": int(account_id),
        "recurrence_rule": recurrence_rule,
        "currency": currency,
    }
    if category_id:
        payload["category_id"] = int(category_id)
    try:
        await api.post("/finance/recurring-transactions", json=payload)
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to create recurring transaction.</p>', status_code=422)

    recurring, accounts, categories = [], [], []
    try:
        recurring = await api.get("/finance/recurring-transactions")
    except httpx.HTTPError:
        pass
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(
        request, "_finance_recurring.html",
        {"recurring": recurring, "accounts": accounts, "categories": categories},
    )


@router.delete("/recurring/{recurring_id}", response_class=HTMLResponse)
async def delete_recurring(recurring_id: int, request: Request):
    try:
        await api.delete(f"/finance/recurring-transactions/{recurring_id}")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm">Failed to delete recurring transaction.</p>', status_code=422)

    recurring, accounts, categories = [], [], []
    try:
        recurring = await api.get("/finance/recurring-transactions")
    except httpx.HTTPError:
        pass
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    return templates.TemplateResponse(
        request, "_finance_recurring.html",
        {"recurring": recurring, "accounts": accounts, "categories": categories},
    )


# --- Statement import ---

_BATCHES_PAGE_SIZE = 20


def _batches_pagination(items: list, offset: int) -> tuple[list, bool, bool]:
    has_next = len(items) > _BATCHES_PAGE_SIZE
    return items[:_BATCHES_PAGE_SIZE], has_next, offset > 0


async def _import_batches_context(offset: int = 0) -> dict:
    batches, accounts = [], []
    try:
        batches = await api.get(
            "/finance/imports", params={"limit": _BATCHES_PAGE_SIZE + 1, "offset": offset}
        )
    except httpx.HTTPError:
        pass
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    batches, has_next, has_prev = _batches_pagination(batches, offset)
    return {
        "batches": batches,
        "accounts_by_id": {a["id"]: a["name"] for a in accounts},
        "batches_offset": offset,
        "batches_has_next": has_next,
        "batches_has_prev": has_prev,
        "batches_page_size": _BATCHES_PAGE_SIZE,
    }


_RULES_CARD_LIMIT = 5
_RULES_PAGE_SIZE = 20


async def _import_rules_shared_context() -> dict:
    categories, accounts = [], []
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    tags = await safe_get("/finance/tags", default=[]) or []
    return {
        "categories": categories,
        "rule_accounts": accounts,
        "rule_known_tags": [t["name"] for t in tags],
        "categories_by_id": {c["id"]: c["name"] for c in categories},
        "accounts_by_id": {a["id"]: a["name"] for a in accounts},
    }


def _rule_apply_url(rule: dict) -> str | None:
    """The transactions page filtered by the rule's conditions, with the bulk-edit dialog open on its tags.

    `search` also matches description and merchant, a little wider than the import match: the bulk-edit preview
    shows exactly what will change before anything does."""
    if not rule.get("tag_names"):
        return None
    params: list[tuple[str, str]] = []
    if rule.get("pattern"):
        params.append(("search", rule["pattern"]))
    if rule.get("account_id"):
        params.append(("account_id", str(rule["account_id"])))
    if rule.get("date_from"):
        params.append(("from_date", rule["date_from"]))
    if rule.get("date_to"):
        params.append(("to_date", rule["date_to"]))
    if rule.get("direction"):
        params.append(("type", rule["direction"]))
    if rule.get("amount") is not None:
        amount = str(abs(Decimal(str(rule["amount"]))))
        params += [("min_amount", amount), ("max_amount", amount)]
    params.append(("bulk_add_tags", ",".join(rule["tag_names"])))
    return "/finance/transactions?" + urlencode(params)


def _with_apply_urls(rules: list[dict]) -> list[dict]:
    return [{**rule, "apply_url": _rule_apply_url(rule)} for rule in rules]


def _rule_form_payload(
    pattern: str | None,
    mode: str,
    amount: str | None,
    account_id: str | None,
    date_from: str | None,
    date_to: str | None,
    direction: str | None,
    description: str | None,
    category_id: str | None,
    transfer_account_id: str | None,
    tag_names: str | None,
) -> dict:
    """Every rule form field, blank as None, so an edit that clears a field clears it."""
    return {
        "pattern": (pattern or "").strip() or None,
        "mode": mode,
        "amount": amount.replace(",", ".").strip() if amount and amount.strip() else None,
        "account_id": int(account_id) if account_id else None,
        "date_from": date_from or None,
        "date_to": date_to or None,
        "direction": direction or None,
        "description": description.strip() if description and description.strip() else None,
        "category_id": int(category_id) if category_id else None,
        "transfer_account_id": int(transfer_account_id) if transfer_account_id else None,
        "tag_names": _parse_tags_field(tag_names),
    }


def _rule_error(exc: httpx.HTTPError, fallback: str) -> str:
    """The backend's reason: a plain detail (update) or the first validation message (create)."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return fallback
    try:
        detail = exc.response.json().get("detail")
    except ValueError:
        return fallback
    if isinstance(detail, list) and detail and isinstance(detail[0], dict):
        return str(detail[0].get("msg", fallback)).removeprefix("Value error, ")
    return detail if isinstance(detail, str) else fallback


async def _import_rules_context() -> dict:
    """Context for the small rules card on the import page: latest 5, no filters."""
    rules = []
    try:
        rules = await api.get("/finance/imports/rules", params={"limit": _RULES_CARD_LIMIT})
    except httpx.HTTPError:
        pass
    context = await _import_rules_shared_context()
    context.update({"rules": _with_apply_urls(rules), "rules_delete_target": "#import-rules", "rules_filters_qs": ""})
    return context


def _parse_rule_query(request: Request) -> tuple[dict, int]:
    qp = request.query_params
    filters = {
        "pattern": qp.get("pattern") or None,
        "mode": qp.get("mode") or None,
        "category_id": qp.get("category_id") or None,
        "account_id": qp.get("account_id") or None,
        "tag": qp.get("tag") or None,
    }
    offset = max(0, int(qp.get("offset", "0") or "0"))
    return filters, offset


def _build_rule_params(filters: dict, offset: int) -> dict:
    params: dict = {"limit": _RULES_PAGE_SIZE + 1, "offset": offset, "sort": "precedence"}
    params.update({k: v for k, v in filters.items() if v})
    return params


def _rule_pagination(items: list, offset: int) -> tuple[list, bool, bool]:
    has_next = len(items) > _RULES_PAGE_SIZE
    return items[:_RULES_PAGE_SIZE], has_next, offset > 0


async def _import_rules_page_context(filters: dict, offset: int) -> dict:
    """Context for the full, filterable, paginated rules page ("See all")."""
    try:
        raw = await api.get("/finance/imports/rules", params=_build_rule_params(filters, offset))
    except httpx.HTTPError:
        raw = []
    rules, has_next, has_prev = _rule_pagination(raw, offset)
    context = await _import_rules_shared_context()
    context.update({
        "rules": _with_apply_urls(rules),
        "has_next": has_next,
        "has_prev": has_prev,
        "query_filters": filters,
        "query_offset": offset,
        "page_size": _RULES_PAGE_SIZE,
        "rules_delete_target": "#import-rules-full",
        "rules_filters_qs": urlencode({**{k: v for k, v in filters.items() if v}, "offset": offset}),
        "show_reorder": True,
    })
    return context


@router.get("/import", response_class=HTMLResponse)
async def import_page(request: Request):
    accounts, providers, grouped_providers = [], [], []
    try:
        accounts = await api.get("/finance/accounts", params={"is_active": "true"})
    except httpx.HTTPError:
        pass
    try:
        providers = await api.get("/finance/imports/providers")
    except httpx.HTTPError:
        pass
    try:
        grouped_providers = await api.get("/finance/imports/providers-grouped")
    except httpx.HTTPError:
        pass

    context = await _import_batches_context()
    context.update(await _import_rules_context())
    context.update({"accounts": accounts, "providers": providers, "grouped_providers": grouped_providers})
    return templates.TemplateResponse(request, "finance_import.html", context)


@router.get("/import/rules", response_class=HTMLResponse)
async def import_rules_fragment(request: Request):
    context = await _import_rules_context()
    return templates.TemplateResponse(request, "_finance_import_rules.html", context)


@router.post("/import/rules", response_class=HTMLResponse)
async def create_import_rule(
    request: Request,
    pattern: Annotated[Optional[str], Form()] = None,
    mode: Annotated[str, Form()] = "auto",
    amount: Annotated[Optional[str], Form()] = None,
    account_id: Annotated[Optional[str], Form()] = None,
    date_from: Annotated[Optional[str], Form()] = None,
    date_to: Annotated[Optional[str], Form()] = None,
    direction: Annotated[Optional[str], Form()] = None,
    description: Annotated[Optional[str], Form()] = None,
    category_id: Annotated[Optional[str], Form()] = None,
    transfer_account_id: Annotated[Optional[str], Form()] = None,
    tag_names: Annotated[Optional[str], Form()] = None,
):
    payload = _rule_form_payload(
        pattern, mode, amount, account_id, date_from, date_to, direction,
        description, category_id, transfer_account_id, tag_names,
    )
    payload = {k: v for k, v in payload.items() if v not in (None, [])}
    rule_error = None
    try:
        await api.post("/finance/imports/rules", json=payload)
    except httpx.HTTPError as exc:
        rule_error = _rule_error(exc, "Failed to create rule.")

    context = await _import_rules_context()
    if rule_error:
        # Re-open the add form with what was typed, so a refused rule is not lost.
        context.update({"rule_error": rule_error, "new_rule": {**payload, "tag_names": payload.get("tag_names", [])}})
    return templates.TemplateResponse(request, "_finance_import_rules.html", context)


@router.patch("/import/rules/{rule_id}", response_class=HTMLResponse)
async def update_import_rule(
    rule_id: int,
    request: Request,
    pattern: Annotated[Optional[str], Form()] = None,
    mode: Annotated[str, Form()] = "auto",
    amount: Annotated[Optional[str], Form()] = None,
    account_id: Annotated[Optional[str], Form()] = None,
    date_from: Annotated[Optional[str], Form()] = None,
    date_to: Annotated[Optional[str], Form()] = None,
    direction: Annotated[Optional[str], Form()] = None,
    description: Annotated[Optional[str], Form()] = None,
    category_id: Annotated[Optional[str], Form()] = None,
    transfer_account_id: Annotated[Optional[str], Form()] = None,
    tag_names: Annotated[Optional[str], Form()] = None,
):
    # Every editable field is sent on every save (not just changed ones) so clearing a
    # field (e.g. removing the category) actually clears it rather than leaving it untouched.
    payload = _rule_form_payload(
        pattern, mode, amount, account_id, date_from, date_to, direction,
        description, category_id, transfer_account_id, tag_names,
    )
    try:
        rule = await api.patch(f"/finance/imports/rules/{rule_id}", json=payload)
    except httpx.HTTPError as exc:
        return HTMLResponse(html.escape(_rule_error(exc, "Failed to update rule.")), status_code=422)

    context = await _import_rules_shared_context()
    if "offset" in request.query_params:
        filters, offset = _parse_rule_query(request)
        context["rules_delete_target"] = "#import-rules-full"
        context["rules_filters_qs"] = urlencode({**{k: v for k, v in filters.items() if v}, "offset": offset})
        context["show_reorder"] = True
    else:
        context["rules_delete_target"] = "#import-rules"
        context["rules_filters_qs"] = ""
    context["rule"] = {**rule, "apply_url": _rule_apply_url(rule)}
    return templates.TemplateResponse(request, "_finance_import_rule_row.html", context)


@router.post("/import/rules/reorder", response_class=HTMLResponse)
async def reorder_import_rules(request: Request):
    try:
        body = await request.json()
        rule_ids = [int(rid) for rid in body["rule_ids"]]
    except (ValueError, KeyError, TypeError):
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Invalid reorder payload.</p>', status_code=422)

    try:
        await api.post("/finance/imports/rules/reorder", json={"rule_ids": rule_ids})
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Failed to save order.</p>', status_code=422)

    filters, offset = _parse_rule_query(request)
    context = await _import_rules_page_context(filters, offset)
    return templates.TemplateResponse(request, "_finance_import_rules_list.html", context)


@router.delete("/import/rules/{rule_id}", response_class=HTMLResponse)
async def delete_import_rule(rule_id: int, request: Request):
    try:
        await api.delete(f"/finance/imports/rules/{rule_id}")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Failed to delete rule.</p>', status_code=422)

    if "offset" in request.query_params:
        filters, offset = _parse_rule_query(request)
        context = await _import_rules_page_context(filters, offset)
        return templates.TemplateResponse(request, "_finance_import_rules_list.html", context)

    context = await _import_rules_context()
    return templates.TemplateResponse(request, "_finance_import_rules.html", context)


@router.get("/import/rules/all", response_class=HTMLResponse)
async def import_rules_page(request: Request):
    filters, offset = _parse_rule_query(request)
    context = await _import_rules_page_context(filters, offset)
    return templates.TemplateResponse(request, "finance_import_rules.html", context)


@router.get("/import/rules/all/list", response_class=HTMLResponse)
async def import_rules_list_fragment(request: Request):
    filters, offset = _parse_rule_query(request)
    context = await _import_rules_page_context(filters, offset)
    return templates.TemplateResponse(request, "_finance_import_rules_list.html", context)


@router.get("/import/batches", response_class=HTMLResponse)
async def import_batches_fragment(request: Request):
    offset = max(0, int(request.query_params.get("offset", "0") or "0"))
    context = await _import_batches_context(offset)
    return templates.TemplateResponse(request, "_finance_import_batches.html", context)


@router.get("/import/pending-installments", response_class=HTMLResponse)
async def pending_installments_fragment(request: Request):
    account_id = request.query_params.get("account_id")
    plans = []
    if account_id:
        try:
            plans = await api.get("/finance/imports/pending-installments", params={"account_id": account_id})
        except httpx.HTTPError:
            pass
    return templates.TemplateResponse(
        request, "_finance_import_pending_installments.html", {"plans": plans}
    )


async def _installment_plan_accounts_context() -> dict:
    accounts = []
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    return {"accounts": accounts, "accounts_by_id": {a["id"]: a["name"] for a in accounts}}


@router.get("/installments", response_class=HTMLResponse)
async def installment_plans_page(request: Request):
    qp = request.query_params
    account_id = qp.get("account_id") or None
    hide_completed = qp.get("hide_completed") == "true"
    params = {k: v for k, v in {"account_id": account_id, "status": "open" if hide_completed else None}.items() if v}
    plans = []
    try:
        plans = await api.get("/finance/installment-plans", params=params)
    except httpx.HTTPError:
        pass
    plans.sort(key=lambda p: (p["status"] != "open", -float(p.get("original_amount") or 0)))
    missing_months = []
    try:
        missing_months = await api.get(
            "/finance/installment-plans/missing", params={"account_id": account_id} if account_id else None
        )
    except httpx.HTTPError:
        pass
    missing_by_plan: dict[int, int] = {}
    for month in missing_months:
        for item in month["items"]:
            missing_by_plan[item["plan_id"]] = missing_by_plan.get(item["plan_id"], 0) + 1
    interest_total = sum(float(p["total_interest_paid"]) for p in plans)
    duty_total = sum(float(p["total_duty_paid"]) for p in plans)
    context = await _installment_plan_accounts_context()
    context.update({
        "plans": plans,
        "interest_total": interest_total,
        "duty_total": duty_total,
        "query_account_id": account_id,
        "hide_completed": hide_completed,
        "missing_months": missing_months,
        "missing_by_plan": missing_by_plan,
    })
    return templates.TemplateResponse(request, "finance_installments.html", context)


@router.post("/installments", response_class=HTMLResponse)
async def create_installment_plan(
    request: Request,
    account_id: Annotated[int, Form()],
    description: Annotated[str, Form()],
    total_installments: Annotated[int, Form()],
    opened_date: Annotated[str, Form()],
    pattern: Annotated[str, Form()],
    amount: Annotated[Optional[str], Form()] = None,
    mode: Annotated[str, Form()] = "auto",
):
    payload: dict = {
        "account_id": account_id,
        "description": description,
        "total_installments": total_installments,
        "opened_date": opened_date,
        "pattern": pattern,
        "mode": mode,
    }
    if amount:
        payload["amount"] = amount
    try:
        await api.post("/finance/installment-plans", json=payload)
    except httpx.HTTPStatusError as exc:
        detail = html.escape(_extract_error_detail(exc, "Could not create installment plan."))
        return HTMLResponse(f'<p class="text-[#E24B4A] text-sm px-1">{detail}</p>', status_code=422)
    return RedirectResponse("/finance/installments", status_code=303)


@router.get("/installments/{plan_id}", response_class=HTMLResponse)
async def installment_plan_detail_page(plan_id: int, request: Request):
    try:
        plan = await api.get(f"/finance/installment-plans/{plan_id}")
    except httpx.HTTPStatusError:
        return HTMLResponse("Installment plan not found", status_code=404)
    transactions = []
    try:
        transactions = await api.get(
            "/finance/transactions",
            params={"installment_plan_id": plan_id, "sort": "date_asc", "limit": 200},
        )
    except httpx.HTTPError:
        pass
    slots = []
    try:
        slots = await api.get(f"/finance/installment-plans/{plan_id}/slots")
    except httpx.HTTPError:
        pass
    categories = []
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    tags = await _try_get("/finance/tags") or []
    context = await _installment_plan_accounts_context()
    context.update({
        "plan": plan,
        "transactions": transactions,
        "slots": slots,
        "categories": categories,
        "tags": tags,
        "currency_symbols": await _currency_symbols(),
    })
    return templates.TemplateResponse(request, "finance_installment_detail.html", context)


@router.post("/installments/{plan_id}/delete", response_class=HTMLResponse)
async def delete_installment_plan(plan_id: int):
    try:
        await api.delete(f"/finance/installment-plans/{plan_id}")
    except httpx.HTTPError:
        pass
    return RedirectResponse("/finance/installments", status_code=303)


@router.post("/installments/relink", response_class=HTMLResponse)
async def relink_installment_orphans():
    try:
        await api.post("/finance/installment-plans/relink")
    except httpx.HTTPError:
        pass
    return RedirectResponse("/finance/installments", status_code=303)


@router.post("/installments/{plan_id}/transactions/{transaction_id}/unlink", response_class=HTMLResponse)
async def unlink_installment_plan_transaction(plan_id: int, transaction_id: int):
    try:
        await api.post(f"/finance/installment-plans/{plan_id}/transactions/{transaction_id}/unlink")
    except httpx.HTTPError:
        pass
    return RedirectResponse(f"/finance/installments/{plan_id}", status_code=303)


@router.post("/import/preview", response_class=HTMLResponse)
async def import_preview(
    request: Request,
    file: UploadFile = File(...),
    account_id: Annotated[str, Form()] = "",
    provider: Annotated[Optional[str], Form()] = None,
):
    content = await file.read()
    data: dict = {"account_id": account_id}
    if provider:
        data["provider"] = provider
    try:
        preview = await api.post_multipart(
            "/finance/imports/preview",
            data=data,
            files={"file": (file.filename or "statement.csv", content, file.content_type or "text/csv")},
        )
    except httpx.HTTPStatusError as exc:
        detail = html.escape(
            _extract_error_detail(exc, "Could not parse this file. Check that it is a supported bank statement export.")
        )
        return HTMLResponse(f'<p class="text-[#E24B4A] text-sm px-1">{detail}</p>', status_code=422)
    except httpx.HTTPError:
        return HTMLResponse(
            '<p class="text-[#E24B4A] text-sm px-1">Could not parse this file. '
            'Check that it is a supported bank statement export.</p>',
            status_code=422,
        )

    accounts, categories, tags = [], [], []
    try:
        accounts = await api.get("/finance/accounts")
    except httpx.HTTPError:
        pass
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    try:
        tags = await api.get("/finance/tags")
    except httpx.HTTPError:
        pass

    return templates.TemplateResponse(
        request, "_finance_import_review.html",
        {
            "preview": preview,
            "accounts": accounts,
            "categories": categories,
            "tags": tags,
            "accounts_by_id": {a["id"]: a["name"] for a in accounts},
            "currency_symbols": await _currency_symbols(),
        },
    )


def _form_value(form, key: str, default: str = "") -> str:
    value = form.get(key)
    return value if isinstance(value, str) else default


def _extract_error_detail(exc: httpx.HTTPStatusError, fallback: str) -> str:
    """Surface the backend's actual error instead of a flat generic message --
    FastAPI validation failures return `detail` as a list of {loc, msg} objects,
    HTTPException-raised errors return it as a plain string."""
    try:
        body = exc.response.json()
    except ValueError:
        return fallback
    detail = body.get("detail")
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        parts = []
        for item in detail:
            loc = ".".join(str(p) for p in item.get("loc", []) if p != "body")
            msg = item.get("msg", "")
            parts.append(f"{loc}: {msg}" if loc else msg)
        return "; ".join(parts) or fallback
    return fallback


def _timeout_response() -> HTMLResponse:
    # A timeout here doesn't mean the import failed -- the backend commits the batch
    # in one transaction before the (potentially slow) post-commit embedding step, so
    # the rows may already be saved even though this request gave up waiting.
    return HTMLResponse(
        '<p class="text-[#E24B4A] text-sm px-1">Import is taking longer than expected. '
        "It may have completed on the server — check the import history below before retrying.</p>",
        status_code=422,
    )


@router.post("/import/commit", response_class=HTMLResponse)
async def import_commit(request: Request):
    # JSON, not multipart/form-data: statements with >~75 rows produce more
    # form fields than Starlette's request.form() field-count cap allows.
    try:
        form = await request.json()
    except ValueError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Invalid import payload.</p>', status_code=422)
    rows = []
    row_count = int(_form_value(form, "row_count", "0") or "0")
    for i in range(row_count):
        if f"include_{i}" not in form:
            continue
        row: dict = {
            "date_posted": _form_value(form, f"date_{i}"),
            "bank_description": _form_value(form, f"bank_description_{i}"),
            "amount": _form_value(form, f"amount_{i}"),
            "type": _form_value(form, f"type_{i}"),
            "deduplication_hash": _form_value(form, f"hash_{i}"),
        }
        if f"force_{i}" in form:
            row["force"] = True
        balance_after = _form_value(form, f"balance_after_{i}")
        if balance_after:
            row["balance_after"] = balance_after
        for field in ("description", "merchant", "note"):
            value = _form_value(form, f"{field}_{i}").strip()
            if value:
                row[field] = value
        row_tags = _parse_tags_field(_form_value(form, f"tag_names_{i}"))
        if row_tags:
            row["tag_names"] = row_tags
        if f"trip_tags_{i}" in form:
            trip_tags = _parse_tags_field(_form_value(form, f"trip_tag_names_{i}"))
            if trip_tags:
                row["trip_tag_names"] = trip_tags
        category_id = _form_value(form, f"category_{i}")
        if category_id:
            row["category_id"] = int(category_id)
        counterpart = _form_value(form, f"counterpart_{i}")
        if counterpart:
            row["counterpart_account_id"] = int(counterpart)
        installment_plan_id = _form_value(form, f"installment_plan_id_{i}")
        if installment_plan_id:
            row["installment_plan_id"] = int(installment_plan_id)
        installment_juros = _form_value(form, f"installment_juros_{i}")
        if installment_juros:
            row["installment_juros"] = installment_juros
        installment_duty = _form_value(form, f"installment_duty_{i}")
        if installment_duty:
            row["installment_duty"] = installment_duty
        existing_transaction_id = _form_value(form, f"existing_transaction_id_{i}")
        if existing_transaction_id:
            row["existing_transaction_id"] = int(existing_transaction_id)
        supersedes_installment_plan_id = _form_value(form, f"supersedes_installment_plan_id_{i}")
        if supersedes_installment_plan_id:
            row["supersedes_installment_plan_id"] = int(supersedes_installment_plan_id)
        if f"save_rule_{i}" in form:
            pattern = _form_value(form, f"rule_pattern_{i}").strip()
            if pattern:
                row["save_rule"] = True
                row["rule_pattern"] = pattern
                row["rule_mode"] = _form_value(form, f"rule_mode_{i}", "auto")
                if _form_value(form, f"rule_match_amount_{i}"):
                    row["rule_match_amount"] = True
        rows.append(row)

    plan_actions = []
    plan_action_count = int(_form_value(form, "plan_action_count", "0") or "0")
    for j in range(plan_action_count):
        if f"plan_include_{j}" not in form:
            continue
        action: dict = {
            "plan_ref": _form_value(form, f"plan_ref_{j}"),
            "description": _form_value(form, f"plan_description_{j}"),
            "total_installments": int(_form_value(form, f"plan_total_installments_{j}", "0") or "0"),
            "original_amount": _form_value(form, f"plan_original_amount_{j}") or None,
        }
        matched_transaction_id = _form_value(form, f"plan_matched_transaction_id_{j}")
        if matched_transaction_id:
            action["matched_transaction_id"] = int(matched_transaction_id)
        plan_actions.append(action)

    payload: dict = {
        "account_id": int(_form_value(form, "account_id", "0")),
        "provider": _form_value(form, "provider"),
        "source_file": _form_value(form, "source_file") or None,
        "stored_file": _form_value(form, "stored_file") or None,
        "currency": _form_value(form, "currency", "EUR") or "EUR",
        "period_start": _form_value(form, "period_start") or None,
        "period_end": _form_value(form, "period_end") or None,
        "closing_balance": _form_value(form, "closing_balance") or None,
        "rows": rows,
        "installment_plan_actions": plan_actions,
        "tag_names": _parse_tags_field(_form_value(form, "tag_names")),
    }
    try:
        result = await api.post("/finance/imports/commit", json=payload, timeout=_IMPORT_COMMIT_TIMEOUT)
    except httpx.HTTPStatusError as exc:
        detail = html.escape(_extract_error_detail(exc, "Import failed."))
        return HTMLResponse(f'<p class="text-[#E24B4A] text-sm px-1">{detail}</p>', status_code=422)
    except httpx.TimeoutException:
        return _timeout_response()
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Import failed.</p>', status_code=422)

    return templates.TemplateResponse(request, "_finance_import_result.html", {"result": result})


@router.post("/import/detect-currencies", response_class=HTMLResponse)
async def import_detect_currencies(
    request: Request,
    file: UploadFile = File(...),
    provider: Annotated[str, Form()] = "",
):
    content = await file.read()
    try:
        detection = await api.post_multipart(
            "/finance/imports/detect-currencies",
            data={"provider": provider},
            files={"file": (file.filename or "statement.csv", content, file.content_type or "text/csv")},
        )
    except httpx.HTTPStatusError as exc:
        detail = html.escape(_extract_error_detail(exc, "Could not read this file."))
        return HTMLResponse(f'<p class="text-[#E24B4A] text-sm px-1">{detail}</p>', status_code=422)
    except httpx.HTTPError:
        return HTMLResponse(
            '<p class="text-[#E24B4A] text-sm px-1">Could not read this file.</p>', status_code=422
        )

    return templates.TemplateResponse(
        request, "_finance_import_currency_map.html", {"detection": detection}
    )


@router.post("/import/preview-grouped", response_class=HTMLResponse)
async def import_preview_grouped(
    request: Request,
    file: UploadFile = File(...),
    provider: Annotated[str, Form()] = "",
    account_map: Annotated[str, Form()] = "{}",
):
    content = await file.read()
    try:
        preview = await api.post_multipart(
            "/finance/imports/preview-grouped",
            data={"provider": provider, "account_map": account_map},
            files={"file": (file.filename or "statement.csv", content, file.content_type or "text/csv")},
        )
    except httpx.HTTPStatusError as exc:
        detail = html.escape(_extract_error_detail(exc, "Could not preview this import."))
        return HTMLResponse(f'<p class="text-[#E24B4A] text-sm px-1">{detail}</p>', status_code=422)
    except httpx.HTTPError:
        return HTMLResponse(
            '<p class="text-[#E24B4A] text-sm px-1">Could not preview this import.</p>', status_code=422
        )

    categories, tags = [], []
    try:
        categories = await api.get("/finance/categories")
    except httpx.HTTPError:
        pass
    try:
        tags = await api.get("/finance/tags")
    except httpx.HTTPError:
        pass

    return templates.TemplateResponse(
        request, "_finance_import_review_grouped.html", {"preview": preview, "categories": categories, "tags": tags}
    )


@router.post("/import/commit-grouped", response_class=HTMLResponse)
async def import_commit_grouped(request: Request):
    try:
        form = await request.json()
    except ValueError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Invalid import payload.</p>', status_code=422)

    rows = []
    row_count = int(_form_value(form, "row_count", "0") or "0")
    for i in range(row_count):
        if f"include_{i}" not in form:
            continue
        row: dict = {
            "date_posted": _form_value(form, f"date_{i}"),
            "bank_description": _form_value(form, f"bank_description_{i}"),
            "amount": _form_value(form, f"amount_{i}"),
            "type": _form_value(form, f"type_{i}"),
            "currency": _form_value(form, f"currency_{i}"),
            "deduplication_hash": _form_value(form, f"hash_{i}"),
        }
        if f"force_{i}" in form:
            row["force"] = True
        balance_after = _form_value(form, f"balance_after_{i}")
        if balance_after:
            row["balance_after"] = balance_after
        for field in ("description", "merchant", "note"):
            value = _form_value(form, f"{field}_{i}").strip()
            if value:
                row[field] = value
        row_tags = _parse_tags_field(_form_value(form, f"tag_names_{i}"))
        if row_tags:
            row["tag_names"] = row_tags
        if f"trip_tags_{i}" in form:
            trip_tags = _parse_tags_field(_form_value(form, f"trip_tag_names_{i}"))
            if trip_tags:
                row["trip_tag_names"] = trip_tags
        category_id = _form_value(form, f"category_{i}")
        if category_id:
            row["category_id"] = int(category_id)
        counterpart = _form_value(form, f"counterpart_{i}")
        if counterpart:
            row["counterpart_account_id"] = int(counterpart)
        transfer_pair_key = _form_value(form, f"transfer_pair_key_{i}")
        if transfer_pair_key:
            row["transfer_pair_key"] = transfer_pair_key
        if f"save_rule_{i}" in form:
            pattern = _form_value(form, f"rule_pattern_{i}").strip()
            if pattern:
                row["save_rule"] = True
                row["rule_pattern"] = pattern
                row["rule_mode"] = _form_value(form, f"rule_mode_{i}", "auto")
                if _form_value(form, f"rule_match_amount_{i}"):
                    row["rule_match_amount"] = True
        rows.append(row)

    try:
        account_map = json.loads(_form_value(form, "account_map", "{}"))
    except json.JSONDecodeError:
        account_map = {}

    payload: dict = {
        "provider": _form_value(form, "provider"),
        "source_file": _form_value(form, "source_file") or None,
        "stored_file": _form_value(form, "stored_file") or None,
        "account_map": account_map,
        "rows": rows,
        "tag_names": _parse_tags_field(_form_value(form, "tag_names")),
    }
    try:
        result = await api.post(
            "/finance/imports/commit-grouped", json=payload, timeout=_IMPORT_COMMIT_TIMEOUT
        )
    except httpx.HTTPStatusError as exc:
        detail = html.escape(_extract_error_detail(exc, "Import failed."))
        return HTMLResponse(f'<p class="text-[#E24B4A] text-sm px-1">{detail}</p>', status_code=422)
    except httpx.TimeoutException:
        return _timeout_response()
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Import failed.</p>', status_code=422)

    return templates.TemplateResponse(request, "_finance_import_result_grouped.html", {"result": result})


@router.get("/import/batches/{batch_id}/file")
async def download_import_batch_file(batch_id: int):
    try:
        content, content_type = await api.get_bytes(f"/finance/imports/{batch_id}/file")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">File not available.</p>', status_code=404)
    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="statement-batch-{batch_id}.csv"'},
    )


@router.delete("/import/batches/{batch_id}", response_class=HTMLResponse)
async def delete_import_batch(batch_id: int, request: Request):
    offset = max(0, int(request.query_params.get("offset", "0") or "0"))
    try:
        await api.delete(f"/finance/imports/{batch_id}")
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-[#E24B4A] text-sm px-1">Failed to delete import batch.</p>', status_code=422)
    context = await _import_batches_context(offset)
    return templates.TemplateResponse(request, "_finance_import_batches.html", context)
