from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.features.finance.planning.service import PlanningService, monthly_equivalent, parse_account_ids
from app.features.finance.settings.schemas import FinanceSettingsRead

D = Decimal
TODAY = date(2026, 12, 13)


class TestHelpers:
    def test_parse_account_ids(self):
        assert parse_account_ids("3, 5,x,,7") == [3, 5, 7]
        assert parse_account_ids("") == []

    @pytest.mark.parametrize("rule,expected", [
        ("FREQ=MONTHLY", "100.00"),
        ("FREQ=MONTHLY;INTERVAL=2", "50.00"),
        ("FREQ=YEARLY", "8.33"),
        ("FREQ=WEEKLY", "433.33"),
        ("FREQ=WEEKLY;INTERVAL=2", "216.67"),
    ])
    def test_monthly_equivalent(self, rule, expected):
        assert monthly_equivalent(rule, D("100")) == D(expected)


def _rule(**overrides):
    rule = MagicMock()
    for key, value in dict(id=1, type="expense", currency="EUR", merchant="Landlord", account_id=1, amount=D("500"), recurrence_rule="FREQ=MONTHLY").items():
        setattr(rule, key, value)
    for key, value in overrides.items():
        setattr(rule, key, value)
    return rule


def _plan(**overrides):
    plan = MagicMock()
    for key, value in dict(account_id=1, total_installments=10, captured_installments=4, original_amount=D("600")).items():
        setattr(plan, key, value)
    for key, value in overrides.items():
        setattr(plan, key, value)
    return plan


@pytest.fixture
def service():
    svc = PlanningService.__new__(PlanningService)
    svc._repo = AsyncMock()
    svc._accounts = AsyncMock()
    svc._recurring = AsyncMock()
    svc._settings = AsyncMock()
    svc._loans = AsyncMock()
    svc._installments = AsyncMock()
    svc._settings.get.return_value = FinanceSettingsRead(cycle_start_day=1)
    svc._recurring.list_active.return_value = []
    svc._loans.list.return_value = []
    svc._installments.list.return_value = []
    svc._repo.monthly_flow.return_value = []
    return svc


@pytest.fixture(autouse=True)
def _today():
    with patch("app.features.finance.planning.service.local_today", return_value=TODAY):
        yield


def _months(totals):
    return [(f"2026-{i + 1:02d}", D("2000"), D(str(t)), D(str(t)) / 2) for i, t in enumerate(totals)]


class TestEmergencyFund:
    async def test_stages_and_next_target(self, service):
        service._repo.monthly_flow.return_value = _months([1000] * 12)
        service._accounts.list.return_value = [MagicMock(id=2, type="savings", balance=D("1500"), is_active=True)]

        result = await service.emergency_fund()

        assert result.typical_monthly_expenses == D("1000.00")
        assert result.target == D("6000.00") and result.target_source == "months"
        assert [(s.months, s.reached) for s in result.stages] == [(1, True), (3, False), (6, False)]
        assert (result.next_stage_months, result.next_stage_amount) == (3, D("3000.00"))
        assert result.months_covered == D("1.50") and result.gap == D("4500.00")
        assert result.account_ids == [2] and result.confidence == "ok"

    async def test_typical_is_the_median_so_one_big_month_does_not_move_it(self, service):
        service._repo.monthly_flow.return_value = _months([900, 1000, 1100, 9000, 1000])
        service._accounts.list.return_value = []

        assert (await service.emergency_fund()).typical_monthly_expenses == D("1000.00")

    async def test_fixed_target_overrides_months(self, service):
        service._settings.get.return_value = FinanceSettingsRead(cycle_start_day=1, emergency_fund_target=5000.0, emergency_fund_months=4)
        service._repo.monthly_flow.return_value = _months([1000] * 6)
        service._accounts.list.return_value = []

        result = await service.emergency_fund()

        assert (result.target, result.target_source) == (D("5000.0"), "fixed")
        assert [s.months for s in result.stages] == [1, 3, 4]

    async def test_configured_accounts_win_and_excluded_never_count(self, service):
        service._settings.get.return_value = FinanceSettingsRead(
            cycle_start_day=1, emergency_fund_account_ids="2,3", planning_excluded_account_ids="3",
        )
        service._repo.monthly_flow.return_value = _months([1000] * 6)
        service._accounts.list.return_value = [
            MagicMock(id=2, type="checking", balance=D("100"), is_active=True),
            MagicMock(id=3, type="savings", balance=D("900"), is_active=True),
        ]

        result = await service.emergency_fund()

        assert result.account_ids == [2] and result.balance == D("100.00")

    async def test_default_accounts_are_active_savings_and_cash_only(self, service):
        service._accounts.list.return_value = [
            MagicMock(id=1, type="checking", balance=D("10"), is_active=True),
            MagicMock(id=2, type="savings", balance=D("20"), is_active=True),
            MagicMock(id=3, type="cash", balance=D("30"), is_active=True),
            MagicMock(id=4, type="credit", balance=D("-5"), is_active=True),
        ]

        assert await service.emergency_fund_accounts() == [2, 3]

    async def test_no_history_is_low_confidence_with_a_note(self, service):
        service._accounts.list.return_value = []

        result = await service.emergency_fund()

        assert result.confidence == "low" and result.target is None and result.target_source == "unknown"
        assert result.stages == [] and result.notes

    async def test_few_months_is_low_confidence(self, service):
        service._repo.monthly_flow.return_value = _months([1000, 1000])
        service._accounts.list.return_value = []

        assert (await service.emergency_fund()).confidence == "low"


class TestCashFlow:
    async def test_splits_committed_and_variable(self, service):
        service._repo.monthly_flow.return_value = [("2026-10", D("2000"), D("1500"), D("900")), ("2026-11", D("2500"), D("1200"), D("900"))]

        result = await service.cash_flow(6)

        october = result.months[0]
        assert (october.committed, october.variable, october.surplus) == (D("900.00"), D("600.00"), D("500.00"))
        assert result.average_income == D("2250.00")
        assert result.confidence == "low"

    async def test_asks_the_repository_for_complete_months_only(self, service):
        await service.cash_flow(6)

        args = service._repo.monthly_flow.await_args.args
        assert args[0] == date(2025, 12, 1) and args[1] == date(2026, 11, 30)

    async def test_upcoming_installments_loans_and_recurring(self, service):
        service._installments.list.return_value = [_plan()]
        service._loans.list.return_value = [MagicMock(payments_remaining=2, never_paid_off=False, monthly_payment=D("300"), payment_recurring_id=None, payment_category_id=None, payment_merchant_pattern=None)]
        service._recurring.list_active.return_value = [_rule(id=1, amount=D("500")), _rule(id=2, type="income"), _rule(id=3, currency="BRL")]

        result = await service.cash_flow(6)

        january, february, march = result.upcoming_committed[:3]
        assert january.period == "2027-01" and february.period == "2027-02"
        # 6 installments of 60 left; two loan payments of 300; the 500 rent every month.
        assert (january.installments, january.loans, january.recurring, january.total) == (D("60.00"), D("300.00"), D("500.00"), D("860.00"))
        assert (march.loans, march.total) == (D("0.00"), D("560.00"))
        assert len(result.upcoming_committed) == 6

    async def test_a_loans_own_recurring_rule_is_not_counted_twice(self, service):
        service._loans.list.return_value = [MagicMock(payments_remaining=12, never_paid_off=False, monthly_payment=D("300"), payment_recurring_id=1, payment_category_id=None, payment_merchant_pattern=None)]
        service._recurring.list_active.return_value = [_rule(id=1, amount=D("300"), merchant="Lender")]

        result = await service.cash_flow(6)

        assert result.upcoming_committed[0].recurring == D("0.00") and result.upcoming_committed[0].total == D("300.00")

    async def test_plans_without_amount_are_counted_and_noted(self, service):
        service._installments.list.return_value = [_plan(original_amount=None)]

        result = await service.cash_flow(6)

        assert result.installment_plans_without_amount == 1
        assert any("no known amount" in n for n in result.notes)

    async def test_excluded_account_is_left_out_of_upcoming(self, service):
        service._settings.get.return_value = FinanceSettingsRead(cycle_start_day=1, planning_excluded_account_ids="1")
        service._installments.list.return_value = [_plan(account_id=1)]
        service._recurring.list_active.return_value = [_rule(account_id=1)]

        result = await service.cash_flow(6)

        assert result.upcoming_committed[0].total == D("0.00") and result.excluded_account_ids == [1]

    async def test_planning_net_income_is_reported(self, service):
        service._settings.get.return_value = FinanceSettingsRead(cycle_start_day=1, planning_net_income=1800.0)

        assert (await service.cash_flow(6)).planning_net_income == D("1800.0")


class TestMonthsToReach:
    def test_rounds_up(self):
        assert PlanningService.months_to_reach(D("750"), D("100")) == 8

    def test_nothing_to_reach(self):
        assert PlanningService.months_to_reach(D("0"), D("0")) == 0

    def test_no_contribution_never_reaches(self):
        assert PlanningService.months_to_reach(D("10"), D("0")) is None
