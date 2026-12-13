from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.features.finance.goals.schemas import GoalCreate, GoalPlanSet, GoalUpdate
from app.features.finance.goals.service import GoalService
from app.features.finance.planning.schemas import EmergencyFundResponse, EmergencyStage

D = Decimal
TODAY = date(2026, 4, 20)


def _goal(**overrides):
    goal = MagicMock()
    values = dict(
        id=1, name="Goal", kind="save", target_amount=D("1000"), target_date=None, account_id=7, loan_id=None,
        priority=100, status="active", notes=None, created_at=datetime(2026, 1, 1), updated_at=datetime(2026, 1, 1),
    )
    for key, value in {**values, **overrides}.items():
        setattr(goal, key, value)
    return goal


def _plan(monthly="100"):
    plan = MagicMock()
    for key, value in dict(id=3, goal_id=1, monthly_contribution=D(monthly), assumptions=None, active=True, created_at=datetime(2026, 1, 1)).items():
        setattr(plan, key, value)
    return plan


@pytest.fixture
def service():
    svc = GoalService.__new__(GoalService)
    svc._repo = AsyncMock()
    svc._accounts = AsyncMock()
    svc._loans = AsyncMock()
    svc._planning = AsyncMock()
    svc._repo.get_active_plan.return_value = None
    return svc


@pytest.fixture(autouse=True)
def _today():
    with patch("app.features.finance.goals.service.local_today", return_value=TODAY):
        yield


class TestSaveGoal:
    async def test_progress_and_projection(self, service):
        service._repo.get.return_value = _goal(target_date=date(2026, 12, 31))
        service._accounts.get.return_value = MagicMock(balance=D("250"))
        service._repo.get_active_plan.return_value = _plan("100")

        result = await service.get(1)

        assert result.current_amount == D("250") and result.target == D("1000")
        assert result.progress_percent == D("25.00") and result.gap == D("750")
        # 750 left at 100 a month: eight months from April lands in December.
        assert result.projected_date == date(2026, 12, 20)
        assert result.on_track is True

    async def test_off_track_when_plan_is_too_small(self, service):
        service._repo.get.return_value = _goal(target_date=date(2026, 8, 1))
        service._accounts.get.return_value = MagicMock(balance=D("250"))
        service._repo.get_active_plan.return_value = _plan("100")

        assert (await service.get(1)).on_track is False

    async def test_without_plan_nothing_is_projected(self, service):
        service._repo.get.return_value = _goal(target_date=date(2026, 8, 1))
        service._accounts.get.return_value = MagicMock(balance=D("250"))

        result = await service.get(1)

        assert result.projected_date is None and result.on_track is None and result.plan is None

    async def test_already_reached(self, service):
        service._repo.get.return_value = _goal()
        service._accounts.get.return_value = MagicMock(balance=D("1500"))

        result = await service.get(1)

        assert result.progress_percent == D("100.00") and result.gap == D("0")
        assert result.projected_date == TODAY


class TestBufferGoal:
    async def test_reads_the_emergency_fund(self, service):
        service._repo.get.return_value = _goal(kind="buffer", target_amount=None, account_id=None)
        service._planning.emergency_fund.return_value = EmergencyFundResponse(
            currency="EUR", account_ids=[1], balance=D("500"), typical_monthly_expenses=D("1000"), months_of_history=12,
            target=D("6000"), target_source="months", months_covered=D("0.50"), gap=D("5500"),
            stages=[EmergencyStage(months=1, amount=D("1000"), reached=False)], next_stage_months=1,
            next_stage_amount=D("1000"), confidence="ok", notes=[],
        )

        result = await service.get(1)

        assert result.current_amount == D("500") and result.target == D("6000")
        assert result.months_covered == D("0.50") and result.next_stage_months == 1


class TestPayOffGoal:
    async def test_progress_follows_the_loan_and_plan_moves_the_payoff(self, service):
        service._repo.get.return_value = _goal(kind="pay_off", loan_id=5, target_amount=None, account_id=None, target_date=date(2026, 12, 31))
        service._loans.get.return_value = MagicMock(
            id=5, principal=D("10000"), principal_repaid=D("2500"), computed_balance_left=D("7500"),
            payoff_date=date(2028, 1, 1),
        )
        service._loans.what_if.return_value = MagicMock(new_payoff_date=date(2026, 11, 1))
        service._repo.get_active_plan.return_value = _plan("500")

        result = await service.get(1)

        assert result.progress_percent == D("25.00") and result.loan_balance_left == D("7500")
        service._loans.what_if.assert_awaited_once_with(5, D("500"), D("0"))
        assert result.projected_date == date(2026, 11, 1) and result.on_track is True


class TestWrites:
    async def test_create_checks_the_account(self, service):
        service._accounts.get.return_value = None

        with pytest.raises(HTTPException) as exc:
            await service.create(GoalCreate(name="x", kind="save", account_id=9, target_amount=D("10")))
        assert exc.value.status_code == 404

    def test_pay_off_needs_a_loan(self):
        with pytest.raises(ValueError):
            GoalCreate(name="x", kind="pay_off")

    async def test_update_missing(self, service):
        service._repo.update.return_value = None
        assert await service.update(1, GoalUpdate(name="x")) is None

    async def test_set_plan_missing_goal(self, service):
        service._repo.get.return_value = None
        assert await service.set_plan(1, GoalPlanSet(monthly_contribution=D("10"))) is None

    async def test_set_plan(self, service):
        service._repo.get.return_value = _goal()
        service._repo.set_plan.return_value = _plan("120")

        plan = await service.set_plan(1, GoalPlanSet(monthly_contribution=D("120")))

        assert plan.monthly_contribution == D("120")

    async def test_plans_list_active_first(self, service):
        old, new = _plan("50"), _plan("80")
        old.active = False
        service._repo.get.return_value = _goal()
        service._repo.list_plans.return_value = [old, new]

        plans = await service.get_plans(1)

        assert [p.active for p in plans] == [True, False]
