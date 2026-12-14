from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.features.finance.loans.schemas import LoanCreate, LoanUpdate
from app.features.finance.loans.service import LoanService

D = Decimal
TODAY = date(2026, 4, 20)


def _loan(**overrides):
    loan = MagicMock()
    values = dict(
        id=1, name="Car", lender="Some Bank", principal=D("12000"), annual_rate=D("12"), apr=None,
        start_date=date(2026, 1, 15), term_months=12, monthly_payment=D("1066.19"), early_repayment_fee_percent=None,
        status="active", notes=None, balance_left=None, balance_as_of=None, payment_recurring_id=None,
        payment_category_id=None, payment_merchant_pattern=None, created_at=datetime(2026, 1, 1), updated_at=datetime(2026, 1, 1),
    )
    for key, value in {**values, **overrides}.items():
        setattr(loan, key, value)
    return loan


@pytest.fixture
def service():
    svc = LoanService.__new__(LoanService)
    svc._repo = AsyncMock()
    return svc


@pytest.fixture(autouse=True)
def _today():
    with patch("app.features.finance.loans.service.local_today", return_value=TODAY):
        yield


class TestProjection:
    async def test_get_computes_balance_and_payoff(self, service):
        service._repo.get.return_value = _loan()

        result = await service.get(1)

        assert result.computed_balance_left == D("9132.95")
        assert result.payments_remaining == 9
        assert result.payoff_date == date(2027, 1, 15)
        assert result.as_of == TODAY

    async def test_get_missing(self, service):
        service._repo.get.return_value = None
        assert await service.get(9) is None

    async def test_list_passes_status(self, service):
        service._repo.list.return_value = [_loan()]

        result = await service.list("active")

        service._repo.list.assert_awaited_once_with("active")
        assert len(result) == 1


class TestCreateUpdate:
    async def test_create_returns_projection(self, service):
        service._repo.create.return_value = _loan()

        result = await service.create(LoanCreate(
            name="Car", principal=D("12000"), annual_rate=D("12"), start_date=date(2026, 1, 15), term_months=12,
            monthly_payment=D("1066.19"),
        ))

        assert result.id == 1

    def test_anchor_fields_go_together(self):
        with pytest.raises(ValueError):
            LoanCreate(
                name="Car", principal=D("1"), annual_rate=D("1"), start_date=date(2026, 1, 1), term_months=1,
                monthly_payment=D("1"), balance_left=D("1"),
            )

    async def test_update_rejects_half_an_anchor(self, service):
        with pytest.raises(HTTPException) as exc:
            await service.update(1, LoanUpdate(balance_left=D("100")))
        assert exc.value.status_code == 422

    async def test_update_missing_loan(self, service):
        service._repo.update.return_value = None
        assert await service.update(1, LoanUpdate(name="x")) is None

    async def test_update_returns_projection(self, service):
        service._repo.update.return_value = _loan(name="Renamed")
        result = await service.update(1, LoanUpdate(name="Renamed"))
        assert result.name == "Renamed"


class TestWhatIf:
    async def test_unknown_fee_has_no_net_saving(self, service):
        service._repo.get.return_value = _loan()

        result = await service.what_if(1, D("0"), D("2000"))

        assert result.fee_known is False and result.net_saving is None
        assert result.interest_saved > 0

    async def test_known_fee_is_netted(self, service):
        service._repo.get.return_value = _loan(early_repayment_fee_percent=D("0.5"))

        result = await service.what_if(1, D("0"), D("2000"))

        assert result.fee == D("10.00")
        assert result.net_saving == result.interest_saved - D("10.00")

    async def test_missing_loan(self, service):
        service._repo.get.return_value = None
        assert await service.what_if(1, D("0"), D("0")) is None


class TestSchedule:
    async def test_points_run_to_zero(self, service):
        service._repo.get.return_value = _loan()

        result = await service.schedule(1, D("0"), D("0"))

        assert result.balance_now == D("9132.95")
        assert len(result.points) == 9
        assert result.points[-1].balance_after == D("0.00")
        assert result.never_paid_off is False and result.as_of == TODAY

    async def test_scenario_is_shorter(self, service):
        service._repo.get.return_value = _loan()

        base = await service.schedule(1, D("0"), D("0"))
        faster = await service.schedule(1, D("300"), D("0"))

        assert len(faster.points) < len(base.points)
        assert faster.extra_monthly == D("300")

    async def test_never_paid_off_has_no_points(self, service):
        service._repo.get.return_value = _loan(monthly_payment=D("50"))

        result = await service.schedule(1, D("0"), D("0"))

        assert result.never_paid_off is True and result.points == []

    async def test_missing_loan(self, service):
        service._repo.get.return_value = None

        assert await service.schedule(9, D("0"), D("0")) is None
