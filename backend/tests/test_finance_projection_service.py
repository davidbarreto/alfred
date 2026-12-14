from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.features.finance.goals.schemas import GoalPlanRead, GoalProgress
from app.features.finance.planning.schemas import CashFlowResponse, EmergencyFundResponse, MonthFlow, UpcomingMonth
from app.features.finance.projection.service import ProjectionService
from app.features.finance.settings.schemas import FinanceSettingsRead

D = Decimal
TODAY = date(2026, 12, 14)
NOW = datetime(2026, 1, 1)


def _flow(income="2000", variable="1000", committed="500", net_income=None, months=6):
    items = [
        MonthFlow(period=f"2026-{m:02d}", income=D(income), expenses=D(variable) + D(committed), committed=D(committed), variable=D(variable), surplus=D(income) - D(variable) - D(committed))
        for m in range(1, months + 1)
    ]
    return CashFlowResponse(
        currency="EUR", months=items, typical_monthly_expenses=D(variable) + D(committed), average_income=D(income), planning_net_income=net_income,
        upcoming_committed=[], installment_plans_without_amount=0, excluded_account_ids=[], confidence="ok", notes=[],
    )


def _fund(balance="0"):
    return EmergencyFundResponse(
        currency="EUR", account_ids=[1], balance=D(balance), typical_monthly_expenses=D("1500"), months_of_history=6, target=D("4500"),
        target_source="months", months_covered=D("0"), gap=D("4500"), stages=[], next_stage_months=1, next_stage_amount=D("1500"),
        confidence="ok", notes=[],
    )


def _goal(**o):
    base = dict(
        id=1, name="Fund", kind="buffer", target_amount=None, target_date=None, account_id=None, loan_id=None, priority=100,
        status="active", notes=None, created_at=NOW, updated_at=NOW, current_amount=D("0"), target=D("4500"), progress_percent=D("0"),
        gap=D("4500"), plan=GoalPlanRead(id=1, goal_id=1, monthly_contribution=D("250"), assumptions=None, active=True, created_at=NOW),
        projected_date=None, on_track=None,
    )
    return GoalProgress(**{**base, **o})


@pytest.fixture
def service():
    svc = ProjectionService.__new__(ProjectionService)
    svc._planning = AsyncMock()
    svc._goals = AsyncMock()
    svc._loans = AsyncMock()
    svc._settings = AsyncMock()
    svc._planning.cash_flow.return_value = _flow()
    svc._planning.emergency_fund.return_value = _fund()
    svc._planning.committed_series.return_value = [UpcomingMonth(period="2027-01", installments=D("0"), loans=D("0"), recurring=D("500"), total=D("500"))] * 120
    svc._settings.get.return_value = FinanceSettingsRead(cycle_start_day=1, inflation_rate=0.0, income_growth_rate=0.0, emergency_fund_months=3)
    svc._goals.list.return_value = [_goal()]
    svc._loans.list.return_value = []
    return svc


@pytest.fixture(autouse=True)
def _today():
    with patch("app.features.finance.projection.service.local_today", return_value=TODAY):
        yield


def _milestone(result, code):
    return next(m for m in result.milestones if m.code == code)


class TestProject:
    async def test_dates_per_scenario_with_the_plan_slower_than_the_ladder(self, service):
        result = await service.project()

        target = _milestone(result, "buffer_target")
        # Plan: 250 a month toward 4500 = 18 months from Dec 2026; the ladder puts all of the 500 surplus in: 9 months.
        assert target.plan == "2028-06" and target.current == "2027-09"
        assert target.cautious is not None and target.cautious >= target.plan
        assert _milestone(result, "buffer_1").plan == "2027-06"

    async def test_what_if_extra_monthly_moves_the_dates(self, service):
        base = _milestone(await service.project(), "buffer_target").current
        faster = _milestone(await service.project(extra_monthly=D("500")), "buffer_target").current
        assert faster < base

    async def test_what_if_one_off_purchase_delays_them(self, service):
        base = _milestone(await service.project(), "buffer_1").current
        later = _milestone(await service.project(one_off_amount=D("1000")), "buffer_1").current
        assert later > base

    async def test_a_loan_gets_a_payoff_month_and_debt_free(self, service):
        loan = MagicMock(annual_rate=D("0"), computed_balance_left=D("1000"), monthly_payment=D("100"), never_paid_off=False)
        loan.id, loan.name = 5, "Car"
        service._loans.list.return_value = [loan]

        result = await service.project()

        assert _milestone(result, "loan:5").plan == "2027-10"
        assert _milestone(result, "debt_free").plan == "2027-10"

    async def test_a_loan_that_never_ends_is_left_out_with_a_note(self, service):
        loan = MagicMock(annual_rate=D("30"), computed_balance_left=D("1000"), monthly_payment=D("1"), never_paid_off=True)
        loan.id, loan.name = 5, "Bad"
        service._loans.list.return_value = [loan]

        result = await service.project()

        assert not [m for m in result.milestones if m.code == "loan:5"]
        assert any("does not cover its interest" in n for n in result.notes)

    async def test_a_goal_missing_its_date_says_what_would_reach_it(self, service):
        goal = _goal(id=2, name="Trip", kind="save", account_id=3, target_date=date(2027, 4, 14), current_amount=D("0"), target=D("3000"), gap=D("3000"),
                     plan=GoalPlanRead(id=2, goal_id=2, monthly_contribution=D("100"), assumptions=None, active=True, created_at=NOW))
        service._goals.list.return_value = [goal]

        result = await service.project()

        trip = _milestone(result, "goal:2")
        assert trip.plan == "2029-06" and trip.needed_monthly == D("750.00")
        assert "misses the target date" in trip.note

    async def test_not_enough_history_says_so(self, service):
        service._planning.cash_flow.return_value = _flow(months=0)

        result = await service.project()

        assert result.milestones == [] and "Not enough history" in result.notes[0]

    async def test_series_only_when_asked(self, service):
        assert (await service.project()).series == []
        series = (await service.project(with_series=True)).series
        assert series[0].month == "2027-01" and len(series) == 120

    async def test_few_months_of_data_widens_the_wording(self, service):
        service._planning.cash_flow.return_value = _flow(months=2)

        assert any("rough guess" in n for n in (await service.project()).notes)


class TestComparePurchases:
    async def test_a_big_purchase_delays_the_buffer_and_an_unpriced_item_is_reported(self, service):
        effects, _ = await service.compare_purchases([("Cable", D("5")), ("Laptop", D("3000")), ("Mystery", None)])

        by_name = {e.name: e for e in effects}
        assert by_name["Mystery"].verdict == "unpriced" and by_name["Mystery"].delays == []
        big = by_name["Laptop"]
        assert big.verdict == "delays"
        buffer_delay = next(d for d in big.delays if d.code == "buffer_target")
        assert buffer_delay.months_later and buffer_delay.months_later > 0
        assert buffer_delay.label.startswith("Emergency fund") and buffer_delay.was < buffer_delay.now

    async def test_no_history_means_unknown_with_the_reason(self, service):
        service._planning.cash_flow.return_value = _flow(months=0)

        effects, notes = await service.compare_purchases([("Laptop", D("100"))])

        assert effects[0].verdict == "unknown" and any("Not enough history" in n for n in notes)
