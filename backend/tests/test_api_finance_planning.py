from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.features.finance.goals.schemas import GoalPlanRead, GoalProgress
from app.features.finance.loans.schemas import LoanProjection, LoanSchedule, LoanSchedulePoint, LoanWhatIf
from app.features.finance.affordability.schemas import WishlistAffordability
from app.features.finance.planning.schemas import CashFlowResponse, EmergencyFundResponse
from app.features.finance.upcoming.schemas import UpcomingResponse

AUTH = {"Authorization": "Bearer test-api-token"}
D = Decimal
NOW = datetime(2026, 1, 1)


def _loan(**o):
    base = dict(
        id=1, name="Car", lender=None, principal=D("1000"), annual_rate=D("10"), apr=None, start_date=date(2026, 1, 1),
        term_months=12, monthly_payment=D("90"), early_repayment_fee_percent=None, status="active", notes=None,
        balance_left=None, balance_as_of=None, payment_recurring_id=None, payment_category_id=None,
        payment_merchant_pattern=None, created_at=NOW, updated_at=NOW, as_of=date(2026, 6, 1),
        computed_balance_left=D("500"), principal_repaid=D("500"), progress_percent=D("50.00"), next_payment_date=date(2026, 7, 1),
        next_payment_interest=D("4"), next_payment_principal=D("86"), payoff_date=date(2027, 1, 1), payments_remaining=7,
        interest_remaining=D("30"), never_paid_off=False,
    )
    return LoanProjection(**{**base, **o})


def _goal(**o):
    base = dict(
        id=1, name="Fund", kind="buffer", target_amount=None, target_date=None, account_id=None, loan_id=None,
        priority=100, status="active", notes=None, created_at=NOW, updated_at=NOW, current_amount=D("100"),
        target=D("1000"), progress_percent=D("10.00"), gap=D("900"), plan=None, projected_date=None, on_track=None,
    )
    return GoalProgress(**{**base, **o})


@pytest.fixture
def loans():
    svc = AsyncMock()
    svc.list.return_value = [_loan()]
    svc.get.return_value = _loan()
    svc.create.return_value = _loan(id=2)
    svc.update.return_value = _loan(name="Renamed")
    svc.what_if.return_value = LoanWhatIf(
        loan_id=1, extra_monthly=D("0"), lump=D("100"), months_saved=1, interest_saved=D("5"), new_payoff_date=date(2026, 12, 1),
        fee=None, net_saving=None, fee_known=False,
    )
    svc.schedule.return_value = LoanSchedule(
        loan_id=1, as_of=date(2026, 6, 1), extra_monthly=D("0"), lump=D("0"), balance_now=D("500"), never_paid_off=False,
        points=[LoanSchedulePoint(due=date(2026, 7, 1), interest=D("4"), principal=D("86"), balance_after=D("414"))],
    )
    return svc


@pytest.fixture
def goals():
    svc = AsyncMock()
    svc.list.return_value = [_goal()]
    svc.get.return_value = _goal()
    svc.create.return_value = _goal(id=2)
    svc.update.return_value = _goal(name="Renamed")
    plan = GoalPlanRead(id=1, goal_id=1, monthly_contribution=D("50"), assumptions=None, active=True, created_at=NOW)
    svc.set_plan.return_value = plan
    svc.get_plans.return_value = [plan]
    return svc


@pytest.fixture
def planning():
    svc = AsyncMock()
    svc.cash_flow.return_value = CashFlowResponse(
        currency="EUR", months=[], typical_monthly_expenses=None, average_income=None, planning_net_income=None,
        upcoming_committed=[], installment_plans_without_amount=0, excluded_account_ids=[], confidence="low", notes=[],
    )
    svc.emergency_fund.return_value = EmergencyFundResponse(
        currency="EUR", account_ids=[], balance=D("0"), typical_monthly_expenses=None, months_of_history=0, target=None,
        target_source="unknown", months_covered=None, gap=None, stages=[], next_stage_months=None, next_stage_amount=None,
        confidence="low", notes=[],
    )
    return svc


@pytest.fixture
def client(loans, goals, planning):
    from app.dependencies import get_affordability_service, get_goal_service, get_loan_service, get_planning_service, get_upcoming_service
    from app.main import app
    upcoming = AsyncMock()
    upcoming.upcoming.return_value = UpcomingResponse(as_of=date(2026, 12, 14), months=6, items=[], monthly_totals=[], priced_total=D("0"), unpriced_count=0)
    affordability = AsyncMock()
    affordability.wishlist.return_value = WishlistAffordability(items=[])
    app.dependency_overrides[get_upcoming_service] = lambda: upcoming
    app.dependency_overrides[get_affordability_service] = lambda: affordability
    app.dependency_overrides[get_loan_service] = lambda: loans
    app.dependency_overrides[get_goal_service] = lambda: goals
    app.dependency_overrides[get_planning_service] = lambda: planning
    yield TestClient(app)
    app.dependency_overrides.clear()


class TestLoans:
    def test_requires_auth(self, client):
        assert client.get("/finance/loans").status_code == 403

    def test_list_and_status_filter(self, client, loans):
        response = client.get("/finance/loans?status=closed", headers=AUTH)

        assert response.status_code == 200 and response.json()[0]["computed_balance_left"] == "500"
        loans.list.assert_awaited_once_with("closed")

    def test_create(self, client):
        response = client.post("/finance/loans", headers=AUTH, json={
            "name": "Car", "principal": "1000", "annual_rate": "10", "start_date": "2026-01-01", "term_months": 12,
            "monthly_payment": "90",
        })

        assert response.status_code == 201 and response.json()["id"] == 2

    def test_create_validates(self, client):
        assert client.post("/finance/loans", headers=AUTH, json={"name": "Car"}).status_code == 422

    def test_get_404(self, client, loans):
        loans.get.return_value = None
        assert client.get("/finance/loans/9", headers=AUTH).status_code == 404

    def test_update_and_404(self, client, loans):
        assert client.patch("/finance/loans/1", headers=AUTH, json={"name": "Renamed"}).json()["name"] == "Renamed"
        loans.update.return_value = None
        assert client.patch("/finance/loans/1", headers=AUTH, json={"name": "x"}).status_code == 404

    def test_what_if(self, client, loans):
        response = client.get("/finance/loans/1/what-if?lump=100", headers=AUTH)

        assert response.status_code == 200 and response.json()["fee_known"] is False
        loans.what_if.assert_awaited_once_with(1, D("0"), D("100"))

    def test_schedule(self, client, loans):
        response = client.get("/finance/loans/1/schedule?extra_monthly=50", headers=AUTH)

        assert response.status_code == 200 and response.json()["points"][0]["balance_after"] == "414"
        loans.schedule.assert_awaited_once_with(1, D("50"), D("0"))

    def test_schedule_404(self, client, loans):
        loans.schedule.return_value = None
        assert client.get("/finance/loans/1/schedule", headers=AUTH).status_code == 404

    def test_schedule_rejects_a_negative_lump(self, client):
        assert client.get("/finance/loans/1/schedule?lump=-1", headers=AUTH).status_code == 422

    def test_what_if_404(self, client, loans):
        loans.what_if.return_value = None
        assert client.get("/finance/loans/1/what-if", headers=AUTH).status_code == 404


class TestGoals:
    def test_requires_auth(self, client):
        assert client.get("/finance/goals").status_code == 403

    def test_list_defaults_to_active(self, client, goals):
        assert client.get("/finance/goals", headers=AUTH).status_code == 200
        goals.list.assert_awaited_once_with("active")

    def test_list_all_means_no_status_filter(self, client, goals):
        assert client.get("/finance/goals?status=all", headers=AUTH).status_code == 200
        goals.list.assert_awaited_once_with(None)

    def test_list_rejects_unknown_status(self, client):
        assert client.get("/finance/goals?status=paused", headers=AUTH).status_code == 422

    def test_create_validates_kind(self, client):
        assert client.post("/finance/goals", headers=AUTH, json={"name": "x", "kind": "pay_off"}).status_code == 422

    def test_create(self, client):
        response = client.post("/finance/goals", headers=AUTH, json={"name": "Fund", "kind": "buffer"})

        assert response.status_code == 201 and response.json()["id"] == 2

    def test_get_update_404(self, client, goals):
        assert client.get("/finance/goals/1", headers=AUTH).status_code == 200
        goals.get.return_value = None
        goals.update.return_value = None
        assert client.get("/finance/goals/1", headers=AUTH).status_code == 404
        assert client.patch("/finance/goals/1", headers=AUTH, json={"name": "x"}).status_code == 404

    def test_plan_set_and_history(self, client, goals):
        assert client.put("/finance/goals/1/plan", headers=AUTH, json={"monthly_contribution": "50"}).json()["monthly_contribution"] == "50"
        assert client.get("/finance/goals/1/plans", headers=AUTH).json()[0]["active"] is True

    def test_plan_404(self, client, goals):
        goals.set_plan.return_value = None
        goals.get_plans.return_value = None
        assert client.put("/finance/goals/1/plan", headers=AUTH, json={"monthly_contribution": "50"}).status_code == 404
        assert client.get("/finance/goals/1/plans", headers=AUTH).status_code == 404


class TestPlanning:
    def test_cash_flow(self, client, planning):
        response = client.get("/finance/planning/cash-flow?months=3", headers=AUTH)

        assert response.status_code == 200 and response.json()["confidence"] == "low"
        planning.cash_flow.assert_awaited_once_with(3)

    def test_cash_flow_months_bounded(self, client):
        assert client.get("/finance/planning/cash-flow?months=13", headers=AUTH).status_code == 422

    def test_emergency_fund(self, client):
        assert client.get("/finance/planning/emergency-fund", headers=AUTH).json()["target_source"] == "unknown"

    def test_requires_auth(self, client):
        assert client.get("/finance/planning/emergency-fund").status_code == 403


class TestUpcomingAndWishlist:
    def test_upcoming_requires_auth_and_bounds_months(self, client):
        assert client.get("/finance/planning/upcoming").status_code == 403
        assert client.get("/finance/planning/upcoming?months=13", headers=AUTH).status_code == 422

    def test_upcoming(self, client):
        response = client.get("/finance/planning/upcoming?months=3", headers=AUTH)

        assert response.status_code == 200 and response.json()["priced_total"] == "0"

    def test_wishlist_affordability(self, client):
        response = client.get("/finance/planning/wishlist-affordability", headers=AUTH)

        assert response.status_code == 200 and response.json() == {"items": [], "notes": []}
