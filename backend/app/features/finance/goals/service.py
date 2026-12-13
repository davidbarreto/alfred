from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.accounts.repository import AccountRepository
from app.features.finance.goals.repository import GoalRepository
from app.features.finance.goals.schemas import (
    GoalCreate,
    GoalPlanRead,
    GoalPlanSet,
    GoalProgress,
    GoalRead,
    GoalUpdate,
)
from app.features.finance.goals.tables import Goal
from app.features.finance.loans.amortization import add_months
from app.features.finance.loans.service import LoanService
from app.features.finance.planning.service import PlanningService
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")


def _percent(current: Decimal, target: Decimal | None) -> Decimal | None:
    if not target or target <= 0:
        return None
    return min((current / target * 100).quantize(_CENT), Decimal("100.00"))


class GoalService:

    def __init__(self, session: AsyncSession) -> None:
        self._repo = GoalRepository(session)
        self._accounts = AccountRepository(session)
        self._loans = LoanService(session)
        self._planning = PlanningService(session)

    async def _validate_links(self, kind: str, account_id: int | None, loan_id: int | None) -> None:
        if account_id is not None and await self._accounts.get(account_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Account {account_id} not found")
        if loan_id is not None and await self._loans.get(loan_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Loan {loan_id} not found")

    async def create(self, data: GoalCreate) -> GoalProgress:
        await self._validate_links(data.kind, data.account_id, data.loan_id)
        goal = await self._repo.create(data)
        logger.info("Goal created: id=%d kind=%s name=%r", goal.id, goal.kind, goal.name)
        return await self._progress(goal, local_today())

    async def update(self, goal_id: int, data: GoalUpdate) -> GoalProgress | None:
        await self._validate_links("", data.account_id, data.loan_id)
        goal = await self._repo.update(goal_id, data)
        if goal is None:
            logger.debug("Goal update: id=%d not found", goal_id)
            return None
        logger.info("Goal updated: id=%d fields=%s", goal_id, list(data.model_dump(exclude_unset=True)))
        return await self._progress(goal, local_today())

    async def get(self, goal_id: int) -> GoalProgress | None:
        goal = await self._repo.get(goal_id)
        return await self._progress(goal, local_today()) if goal else None

    async def list(self, goal_status: str | None = "active") -> list[GoalProgress]:
        today = local_today()
        return [await self._progress(g, today) for g in await self._repo.list(goal_status)]

    async def set_plan(self, goal_id: int, data: GoalPlanSet) -> GoalPlanRead | None:
        if await self._repo.get(goal_id) is None:
            return None
        plan = await self._repo.set_plan(goal_id, data)
        logger.info("Goal plan set: goal_id=%d plan_id=%d", goal_id, plan.id)
        return GoalPlanRead.model_validate(plan)

    async def get_plans(self, goal_id: int) -> list[GoalPlanRead] | None:
        """The goal's plans, the active one first (history after it)."""
        if await self._repo.get(goal_id) is None:
            return None
        plans = await self._repo.list_plans(goal_id)
        return sorted((GoalPlanRead.model_validate(p) for p in plans), key=lambda p: not p.active)

    async def _progress(self, goal: Goal, today: date) -> GoalProgress:
        plan_row = await self._repo.get_active_plan(goal.id)
        plan = GoalPlanRead.model_validate(plan_row) if plan_row else None
        monthly = plan.monthly_contribution if plan else None
        base = GoalRead.model_validate(goal).model_dump()
        extra: dict = {}
        projected: date | None = None

        if goal.kind == "pay_off":
            loan = await self._loans.get(goal.loan_id) if goal.loan_id else None
            if loan is None:
                current, target, gap = Decimal("0"), None, None
            else:
                current, target, gap = loan.principal_repaid, loan.principal, loan.computed_balance_left
                extra = {"loan_balance_left": loan.computed_balance_left, "detail_links": {"loan": f"/finance/loans#loan-{loan.id}"}}
                projected = loan.payoff_date
                if monthly:
                    what = await self._loans.what_if(loan.id, monthly, Decimal("0"))
                    projected = what.new_payoff_date if what else projected
                if loan.computed_balance_left <= 0:
                    projected = today
            progress = _percent(current, target)
        else:
            extra_fields: dict = {}
            if goal.kind == "buffer":
                fund = await self._planning.emergency_fund()
                current = fund.balance
                target = goal.target_amount or fund.target
                extra_fields = {
                    "months_covered": fund.months_covered,
                    "next_stage_months": fund.next_stage_months,
                    "next_stage_amount": fund.next_stage_amount,
                    "detail_links": {"accounts": "/finance/accounts"},
                }
            else:
                account = await self._accounts.get(goal.account_id) if goal.account_id else None
                current = account.balance if account else Decimal("0")
                target = goal.target_amount
                extra_fields = {"detail_links": {"account": f"/finance/transactions?account_id={goal.account_id}"}} if account else {}
            extra = extra_fields
            gap = max(target - current, Decimal("0")) if target is not None else None
            progress = _percent(current, target)
            if gap is not None:
                months = PlanningService.months_to_reach(gap, monthly or Decimal("0"))
                projected = add_months(today, months) if months is not None else None

        on_track = None
        if projected is not None and goal.target_date is not None:
            on_track = projected <= goal.target_date
        return GoalProgress(
            **base, current_amount=current, target=target, progress_percent=progress, gap=gap, plan=plan,
            projected_date=projected, on_track=on_track, **extra,
        )
