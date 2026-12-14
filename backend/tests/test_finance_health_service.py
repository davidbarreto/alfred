from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.features.finance.budgets.schemas import BudgetHistoryCycle, CategoryBudgetStatus
from app.features.finance.goals.schemas import GoalPlanRead
from app.features.finance.health.schemas import HealthSnapshotCreate
from app.features.finance.health.service import HealthService, _growth
from app.features.finance.planning.schemas import CashFlowResponse, EmergencyFundResponse, MonthFlow, UpcomingMonth
from app.features.finance.settings.schemas import FinanceSettingsRead
from app.features.finance.upcoming.schemas import KnownExpense, UpcomingResponse
from app.features.finance.transactions.schemas import (
    NetWorthHistoryItem,
    NetWorthHistoryResponse,
    TransactionCoverageResponse,
    TransactionCountItem,
)

D = Decimal
TODAY = date(2026, 12, 14)


def _flow(income="2000", expenses="1500", months=12, net_income=None, notes=None):
    items = [
        MonthFlow(period=f"2026-{m:02d}" if m <= 11 else "2025-12", income=D(income), expenses=D(expenses), committed=D("600"), variable=D("900"), surplus=D(income) - D(expenses))
        for m in range(1, months + 1)
    ]
    items.sort(key=lambda m: m.period)
    return CashFlowResponse(
        currency="EUR", months=items, typical_monthly_expenses=D(expenses), average_income=D(income), planning_net_income=net_income,
        upcoming_committed=[UpcomingMonth(period="2027-01", installments=D("100"), loans=D("150"), recurring=D("350"), total=D("600"))],
        installment_plans_without_amount=0, excluded_account_ids=[], confidence="ok", notes=notes or [],
    )


def _fund(balance="9000", target="9000", months="6"):
    return EmergencyFundResponse(
        currency="EUR", account_ids=[2], balance=D(balance), typical_monthly_expenses=D("1500"), months_of_history=12, target=D(target),
        target_source="months", months_covered=D(months), gap=max(D(target) - D(balance), D(0)), stages=[], next_stage_months=None,
        next_stage_amount=None, confidence="ok", notes=[],
    )


def _coverage(periods):
    return TransactionCoverageResponse(
        items=[TransactionCountItem(period=p, count=10) for p in periods], from_date=date(2026, 6, 1), to_date=TODAY, group_by="month", account_id=None
    )


@pytest.fixture
def service():
    svc = HealthService.__new__(HealthService)
    svc._planning = AsyncMock()
    svc._goals = AsyncMock()
    svc._loans = AsyncMock()
    svc._accounts = AsyncMock()
    svc._settings = AsyncMock()
    svc._repo = AsyncMock()
    svc._transactions = AsyncMock()
    svc._budgets = AsyncMock()
    svc._upcoming = AsyncMock()
    svc._upcoming.upcoming.return_value = UpcomingResponse(as_of=TODAY, months=3, items=[], monthly_totals=[], priced_total=D(0), unpriced_count=0)
    svc._planning.cash_flow.return_value = _flow()
    svc._planning.emergency_fund.return_value = _fund()
    svc._settings.get.return_value = FinanceSettingsRead(cycle_start_day=1)
    svc._goals.list.return_value = []
    svc._loans.list.return_value = []
    svc._accounts.list.return_value = []
    series = [NetWorthHistoryItem(period=f"2026-{m:02d}", total=D("10000") + 500 * m) for m in range(1, 13)]
    svc._transactions.net_worth_history.return_value = NetWorthHistoryResponse(items=series, from_date=None, to_date=TODAY, currency="EUR", group_by="month")
    svc._transactions.transaction_coverage.return_value = _coverage([f"2026-{m:02d}" for m in range(6, 12)])
    svc._budgets.get_history.return_value = []
    return svc


@pytest.fixture(autouse=True)
def _today():
    with patch("app.features.finance.health.service.local_today", return_value=TODAY):
        yield


def _cycle(spent_by_category, limit="100"):
    items = [
        CategoryBudgetStatus(category_id=i, category_name=name, year_month=date(2026, 11, 1), limit_amount=D(limit), spent=D(spent))
        for i, (name, spent) in enumerate(spent_by_category.items())
    ]
    return BudgetHistoryCycle(year_month="2026-11", from_date=date(2026, 11, 1), to_date=date(2026, 11, 30), items=items)


class TestCheckup:
    async def test_a_healthy_picture_scores_well_without_warnings(self, service):
        result = await service.checkup()

        assert result.score is not None and result.score >= 70
        assert result.warnings == [] and result.confidence == "ok"
        assert result.metrics.income_monthly == D("2000.00") and result.metrics.income_source == "median"
        assert result.metrics.fixed_costs_monthly == D("600.00") and result.metrics.fixed_cost_share == D("0.3")

    async def test_the_planning_net_income_setting_wins_over_observed_income(self, service):
        service._planning.cash_flow.return_value = _flow(net_income=D("1800"))

        result = await service.checkup()

        assert result.metrics.income_monthly == D("1800") and result.metrics.income_source == "planning_net_income"
        assert any("planning net income" in n for n in result.notes)

    async def test_irregular_income_plans_on_the_lower_quartile(self, service):
        flow = _flow()
        for month, income in zip(flow.months, ["500", "3500", "1000", "3000", "800", "3600"] * 2):
            month.income = D(income)
        service._planning.cash_flow.return_value = flow

        result = await service.checkup()

        assert result.metrics.income_source == "lower_quartile"
        assert any("irregular" in n for n in result.notes)

    async def test_an_empty_buffer_is_critical_and_blocks_the_prepay_tip(self, service):
        service._planning.emergency_fund.return_value = _fund(balance="200", months="0.1")
        service._loans.list.return_value = [MagicMock(id=1, annual_rate=D("8"), computed_balance_left=D("9000"), never_paid_off=False, early_repayment_fee_percent=None)]

        result = await service.checkup()

        assert result.warnings[0].code == "no_emergency_fund" and result.warnings[0].severity == "critical"
        assert not [t for t in result.tips if t.code == "prepay_debt"]

    async def test_prepay_tip_uses_the_loan_what_if_with_the_surplus_in_tens(self, service):
        loan = MagicMock(annual_rate=D("7.5"), computed_balance_left=D("9000"), never_paid_off=False, early_repayment_fee_percent=None)
        loan.id, loan.name = 4, "Car"
        service._loans.list.return_value = [loan]
        service._loans.what_if.return_value = MagicMock(interest_saved=D("640"), months_saved=7)

        result = await service.checkup()

        service._loans.what_if.assert_awaited_once_with(4, D("500"), D("0"))
        tip = next(t for t in result.tips if t.code == "prepay_debt")
        assert tip.estimated_gain == D("640.00") and "fee is unknown" in tip.evidence

    async def test_goal_needed_per_month_comes_from_the_gap_and_target_date(self, service):
        plan = GoalPlanRead(id=1, goal_id=1, monthly_contribution=D("100"), assumptions=None, active=True, created_at=date(2026, 1, 1))
        goal = MagicMock(id=1, kind="save", target_date=date(2027, 6, 14), gap=D("1800"), plan=plan, on_track=False)
        goal.name = "Trip"
        service._goals.list.return_value = [goal]

        result = await service.checkup()

        assert "goal_off_pace" in [w.code for w in result.warnings]

    async def test_budgets_count_only_complete_cycles(self, service):
        current = _cycle({"Food": "999"})
        done = [_cycle({"Food": "150", "Fun": "50"}) for _ in range(3)]
        service._budgets.get_history.return_value = [current, *done]

        result = await service.checkup()

        names = [w.title for w in result.warnings if w.code == "budget_always_blown"]
        assert names == ["'Food' was over budget 3 cycles in a row"]
        assert [t.category for t in result.tips if t.code == "budget_reset"] == ["Fun"]

    async def test_missing_months_lower_confidence(self, service):
        service._transactions.transaction_coverage.return_value = _coverage(["2026-06", "2026-07", "2026-08", "2026-11"])

        result = await service.checkup()

        assert result.metrics.missing_months == 2 and result.confidence == "low"
        assert "low_confidence" in [w.code for w in result.warnings]

    async def test_idle_checking_cash_is_the_part_above_two_months_of_expenses(self, service):
        service._planning.emergency_fund.return_value = _fund(balance="5000", months="3.3")
        service._accounts.list.return_value = [MagicMock(id=1, type="checking", balance=D("5000")), MagicMock(id=2, type="savings", balance=D("9000"))]

        result = await service.checkup()

        tip = next(t for t in result.tips if t.code == "move_idle_cash")
        assert tip.estimated_gain == D("2000.00")

    async def test_no_data_at_all_still_answers(self, service):
        service._planning.cash_flow.return_value = _flow(months=0)
        service._planning.emergency_fund.return_value = _fund(balance="0", target="0", months="0")
        service._planning.emergency_fund.return_value.months_covered = None
        service._planning.emergency_fund.return_value.target = None
        service._transactions.net_worth_history.return_value.items = []

        result = await service.checkup()

        assert result.score is None and result.confidence == "low"
        assert any("No income" in n for n in result.notes)


class TestSnapshots:
    async def test_snapshot_stores_the_checkup_and_the_notes(self, service):
        row = MagicMock(id=3, taken_at=date(2026, 12, 14), period_from=TODAY, period_to=TODAY, score=70, confidence="ok",
                        components=[], metrics={}, warnings=[], tips=[], notes="Suggested a buffer top-up")
        service._repo.create.return_value = row

        stored = await service.snapshot(HealthSnapshotCreate(notes="Suggested a buffer top-up"))

        fields = service._repo.create.await_args.kwargs
        assert fields["notes"] == "Suggested a buffer top-up" and fields["score"] is not None
        assert isinstance(fields["metrics"]["income_monthly"], str) and isinstance(fields["warnings"], list)
        assert stored.id == 3

    async def test_history_returns_what_the_repository_has(self, service):
        service._repo.list.return_value = []
        assert await service.history(5) == []
        service._repo.list.assert_awaited_once_with(5)


class TestGrowth:
    def test_needs_six_months_on_both_sides(self):
        assert _growth([D("1")] * 5, [D("1")] * 6) is None

    def test_percent_growth(self):
        assert _growth([D("110")] * 6, [D("100")] * 6) == D("10.0")


async def test_priced_upcoming_spending_beyond_the_surplus_raises_the_warning(service):
    service._upcoming.upcoming.return_value = UpcomingResponse(
        as_of=TODAY, months=3, priced_total=D("5000"), unpriced_count=0, monthly_totals=[],
        items=[KnownExpense(kind="trip", label="Trip", date=date(2027, 1, 20), amount=D("5000"), basis="x")],
    )

    result = await service.checkup()

    assert "upcoming_not_covered" in [w.code for w in result.warnings]
