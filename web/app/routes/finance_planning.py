"""Goals and loans: the list pages, one page per goal and loan, and the forms' writes (proxied to the backend)."""
import asyncio
import logging
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

import app.client as api
from app.shared.forward import forward, safe_get
from app.templates_config import templates

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/finance")

_PLAN_PREVIEW = 5
_SCENARIO_FIELDS = ("extra_monthly", "lump")


def _loan_payments_link(loan: dict) -> str | None:
    """The transactions that pay the loan, by its category link or its merchant text; None when it has neither."""
    if loan.get("payment_category_id"):
        return f"/finance/transactions?category_id={loan['payment_category_id']}"
    if loan.get("payment_merchant_pattern"):
        return "/finance/transactions?" + urlencode({"search": loan["payment_merchant_pattern"]})
    return None


async def _form_choices() -> dict:
    """The accounts, loans and categories the goal and loan forms pick from."""
    accounts, loans, categories = await asyncio.gather(
        safe_get("/finance/accounts", {"is_active": "true"}, default=[]),
        safe_get("/finance/loans", {"status": "active"}, default=[]),
        safe_get("/finance/categories", default=[]),
    )
    return {"accounts": accounts or [], "loans": loans or [], "categories": categories or []}


# --- Goals ---

@router.get("/goals", response_class=HTMLResponse)
async def goals_page(request: Request):
    """Every goal with its progress, and the form to add one."""
    show_all = request.query_params.get("status") == "all"
    goals, choices = await asyncio.gather(
        safe_get("/finance/goals", {"status": "all"} if show_all else None),
        _form_choices(),
    )
    return templates.TemplateResponse(request, "finance_goals.html", {
        "goals": goals or [], "load_failed": goals is None, "show_all": show_all, **choices,
    })


@router.post("/goals")
async def create_goal(request: Request):
    return await forward(api.post("/finance/goals", json=await request.json()), "Could not save the goal.")


@router.get("/goals/{goal_id}", response_class=HTMLResponse)
async def goal_page(request: Request, goal_id: int):
    """One goal: progress, its active plan, the latest plans and the edit and plan forms."""
    goal, plans, choices = await asyncio.gather(
        safe_get(f"/finance/goals/{goal_id}"),
        safe_get(f"/finance/goals/{goal_id}/plans", default=[]),
        _form_choices(),
    )
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    plans = plans or []
    return templates.TemplateResponse(request, "finance_goal.html", {
        "goal": goal, "plans": plans[:_PLAN_PREVIEW], "plan_count": len(plans), **choices,
    })


@router.get("/goals/{goal_id}/plans", response_class=HTMLResponse)
async def goal_plans_page(request: Request, goal_id: int):
    """Every plan the goal has had, newest active first."""
    goal, plans = await asyncio.gather(
        safe_get(f"/finance/goals/{goal_id}"),
        safe_get(f"/finance/goals/{goal_id}/plans", default=[]),
    )
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    return templates.TemplateResponse(request, "finance_goal_plans.html", {"goal": goal, "plans": plans or []})


@router.patch("/goals/{goal_id}")
async def update_goal(request: Request, goal_id: int):
    return await forward(api.patch(f"/finance/goals/{goal_id}", json=await request.json()), "Could not save the goal.")


@router.put("/goals/{goal_id}/plan")
async def set_goal_plan(request: Request, goal_id: int):
    return await forward(api.put(f"/finance/goals/{goal_id}/plan", json=await request.json()), "Could not save the plan.")


# --- Loans ---

@router.get("/loans", response_class=HTMLResponse)
async def loans_page(request: Request):
    """Every loan with its computed balance, interest remaining, next payment and payoff date, and the add form."""
    show_closed = request.query_params.get("status") == "closed"
    loans, choices = await asyncio.gather(
        safe_get("/finance/loans", {"status": "closed" if show_closed else "active"}),
        _form_choices(),
    )
    return templates.TemplateResponse(request, "finance_loans.html", {
        "loans": loans or [], "load_failed": loans is None, "show_closed": show_closed,
        "payment_links": {loan["id"]: _loan_payments_link(loan) for loan in loans or []}, **choices,
    })


@router.post("/loans")
async def create_loan(request: Request):
    return await forward(api.post("/finance/loans", json=await request.json()), "Could not save the loan.")


def _chart_series(schedule: dict) -> dict:
    """The schedule as the chart wants it: dates, balances and the interest and principal of each payment."""
    points = schedule["points"]
    return {
        "labels": [p["due"] for p in points],
        "balance": [float(p["balance_after"]) for p in points],
        "interest": [float(p["interest"]) for p in points],
        "principal": [float(p["principal"]) for p in points],
        "balance_now": float(schedule["balance_now"]),
        "as_of": schedule["as_of"],
    }


@router.get("/loans/{loan_id}", response_class=HTMLResponse)
async def loan_page(request: Request, loan_id: int):
    """One loan: its figures, the balance chart over the installments still to come, the what-if box and the edit form."""
    loan, schedule, choices = await asyncio.gather(
        safe_get(f"/finance/loans/{loan_id}"),
        safe_get(f"/finance/loans/{loan_id}/schedule"),
        _form_choices(),
    )
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    goals = await safe_get("/finance/goals", {"status": "all"}, default=[])
    return templates.TemplateResponse(request, "finance_loan.html", {
        "loan": loan, "payments_link": _loan_payments_link(loan),
        "chart": _chart_series(schedule) if schedule and schedule["points"] else None,
        "goals": [g for g in goals or [] if g.get("loan_id") == loan_id], **choices,
    })


@router.patch("/loans/{loan_id}")
async def update_loan(request: Request, loan_id: int):
    return await forward(api.patch(f"/finance/loans/{loan_id}", json=await request.json()), "Could not save the loan.")


@router.get("/loans/{loan_id}/scenario")
async def loan_scenario(request: Request, loan_id: int):
    """What an extra monthly amount and/or a lump would change: the what-if figures and the new balance line."""
    params = {k: request.query_params[k] for k in _SCENARIO_FIELDS if request.query_params.get(k)}
    what_if, schedule = await asyncio.gather(
        safe_get(f"/finance/loans/{loan_id}/what-if", params),
        safe_get(f"/finance/loans/{loan_id}/schedule", params),
    )
    if what_if is None or schedule is None:
        return JSONResponse({"error": "Could not run the what-if."}, status_code=502)
    return JSONResponse({"what_if": what_if, "chart": _chart_series(schedule)})
