from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.assistant.commands.handlers.finance_planning import PLANNING_COMMANDS, handle_finance_planning
from app.assistant.commands.registry import COMMAND_DEFINITIONS

MODULE = "app.assistant.commands.handlers.finance_planning"


def _model(payload):
    model = MagicMock()
    model.model_dump.return_value = payload
    return model


@pytest.fixture
def loans():
    with patch(f"{MODULE}.LoanService") as cls:
        yield cls.return_value


@pytest.fixture
def goals():
    with patch(f"{MODULE}.GoalService") as cls:
        yield cls.return_value


@pytest.fixture
def planning():
    with patch(f"{MODULE}.PlanningService") as cls:
        yield cls.return_value


def test_every_planning_command_is_registered_for_finance():
    assert PLANNING_COMMANDS <= set(COMMAND_DEFINITIONS["finance"])


class TestCashFlowAndFund:
    async def test_cash_flow_defaults_to_six_months(self, planning):
        planning.cash_flow = AsyncMock(return_value=_model({"months": []}))

        assert await handle_finance_planning("cash_flow", {}, MagicMock()) == {"months": []}
        planning.cash_flow.assert_awaited_once_with(6)

    @pytest.mark.parametrize("months", ["0", "13"])
    async def test_cash_flow_months_are_bounded(self, planning, months):
        with pytest.raises(HTTPException) as exc:
            await handle_finance_planning("cash_flow", {"months": months}, MagicMock())
        assert exc.value.status_code == 400

    async def test_emergency_fund(self, planning):
        planning.emergency_fund = AsyncMock(return_value=_model({"balance": "1"}))

        assert await handle_finance_planning("emergency_fund", {}, MagicMock()) == {"balance": "1"}


class TestLoans:
    async def test_add_builds_a_validated_loan(self, loans):
        loans.create = AsyncMock(return_value=_model({"id": 1}))

        result = await handle_finance_planning("loan_add", {
            "name": "Car", "principal": "10000", "annual_rate": "9.5", "start_date": "2026-01-15", "term_months": "60",
            "monthly_payment": "210.5", "early_repayment_fee_percent": "",
        }, MagicMock())

        data = loans.create.await_args.args[0]
        assert result == {"id": 1}
        assert (data.principal, data.annual_rate, data.start_date, data.term_months) == (Decimal("10000"), Decimal("9.5"), date(2026, 1, 15), 60)
        assert data.early_repayment_fee_percent is None

    async def test_add_rejects_a_missing_field_with_400(self, loans):
        with pytest.raises(HTTPException) as exc:
            await handle_finance_planning("loan_add", {"name": "Car"}, MagicMock())
        assert exc.value.status_code == 400 and "principal" in exc.value.detail

    async def test_list_filters_by_status(self, loans):
        loans.list = AsyncMock(return_value=[_model({"id": 1})])

        assert await handle_finance_planning("loan_list", {"status": "closed"}, MagicMock()) == [{"id": 1}]
        loans.list.assert_awaited_once_with("closed")

    async def test_list_rejects_unknown_status(self, loans):
        with pytest.raises(HTTPException):
            await handle_finance_planning("loan_list", {"status": "paused"}, MagicMock())

    async def test_update_sends_only_the_given_fields_and_empty_clears(self, loans):
        loans.update = AsyncMock(return_value=_model({"id": 2}))

        await handle_finance_planning("loan_update", {"id": "2", "notes": "", "monthly_payment": "250"}, MagicMock())

        assert loans.update.await_args.args[0] == 2
        assert loans.update.await_args.args[1].model_dump(exclude_unset=True) == {"notes": None, "monthly_payment": Decimal("250")}

    async def test_update_without_fields_is_400(self, loans):
        with pytest.raises(HTTPException) as exc:
            await handle_finance_planning("loan_update", {"id": "2"}, MagicMock())
        assert exc.value.status_code == 400

    async def test_update_missing_loan_is_404(self, loans):
        loans.update = AsyncMock(return_value=None)
        with pytest.raises(HTTPException) as exc:
            await handle_finance_planning("loan_update", {"id": "2", "notes": "x"}, MagicMock())
        assert exc.value.status_code == 404

    async def test_projection_without_what_if(self, loans):
        loans.get = AsyncMock(return_value=_model({"id": 3}))

        assert await handle_finance_planning("loan_projection", {"id": "3"}, MagicMock()) == {"id": 3}

    async def test_projection_says_when_the_fee_is_unknown(self, loans):
        loans.get = AsyncMock(return_value=_model({"id": 3}))
        loans.what_if = AsyncMock(return_value=_model({"fee_known": False}))
        loans.what_if.return_value.fee_known = False

        result = await handle_finance_planning("loan_projection", {"id": "3", "lump": "1000"}, MagicMock())

        loans.what_if.assert_awaited_once_with(3, Decimal("0"), Decimal("1000"))
        assert "fee unknown" in result["what_if"]["note"].lower()

    async def test_projection_rejects_a_non_number(self, loans):
        loans.get = AsyncMock(return_value=_model({"id": 3}))
        with pytest.raises(HTTPException):
            await handle_finance_planning("loan_projection", {"id": "3", "lump": "lots"}, MagicMock())


class TestGoals:
    async def test_add(self, goals):
        goals.create = AsyncMock(return_value=_model({"id": 1}))

        await handle_finance_planning("goal_add", {"name": "Fund", "kind": "buffer"}, MagicMock())

        assert goals.create.await_args.args[0].kind == "buffer"

    async def test_add_pay_off_needs_a_loan(self, goals):
        with pytest.raises(HTTPException) as exc:
            await handle_finance_planning("goal_add", {"name": "x", "kind": "pay_off"}, MagicMock())
        assert exc.value.status_code == 400

    async def test_list_defaults_to_active_and_all_means_no_filter(self, goals):
        goals.list = AsyncMock(return_value=[])

        await handle_finance_planning("goal_list", {}, MagicMock())
        await handle_finance_planning("goal_list", {"status": "all"}, MagicMock())

        assert [c.args[0] for c in goals.list.await_args_list] == ["active", None]

    async def test_update_cannot_change_the_kind(self, goals):
        goals.update = AsyncMock(return_value=_model({"id": 1}))

        with pytest.raises(HTTPException):
            await handle_finance_planning("goal_update", {"id": "1", "kind": "save"}, MagicMock())

    async def test_update(self, goals):
        goals.update = AsyncMock(return_value=_model({"id": 1}))

        await handle_finance_planning("goal_update", {"id": "1", "status": "achieved"}, MagicMock())

        assert goals.update.await_args.args[1].status == "achieved"

    async def test_plan_set_and_get(self, goals):
        goals.set_plan = AsyncMock(return_value=_model({"id": 9}))
        goals.get_plans = AsyncMock(return_value=[_model({"id": 9})])

        assert await handle_finance_planning("goal_plan_set", {"id": "1", "monthly_contribution": "150"}, MagicMock()) == {"id": 9}
        assert goals.set_plan.await_args.args[1].monthly_contribution == Decimal("150")
        assert await handle_finance_planning("goal_plan_get", {"id": "1"}, MagicMock()) == [{"id": 9}]

    async def test_plan_for_missing_goal_is_404(self, goals):
        goals.set_plan = AsyncMock(return_value=None)
        goals.get_plans = AsyncMock(return_value=None)

        for command, args in (("goal_plan_set", {"id": "1", "monthly_contribution": "1"}), ("goal_plan_get", {"id": "1"})):
            with pytest.raises(HTTPException) as exc:
                await handle_finance_planning(command, args, MagicMock())
            assert exc.value.status_code == 404


class TestProjectionCommand:
    @pytest.fixture
    def projection(self):
        with patch(f"{MODULE}.ProjectionService") as cls:
            cls.return_value.project = AsyncMock(return_value=_model({"milestones": []}))
            yield cls.return_value

    async def test_defaults_to_the_full_horizon_without_what_ifs(self, projection):
        assert await handle_finance_planning("projection", {}, MagicMock()) == {"milestones": []}
        projection.project.assert_awaited_once_with(Decimal("0"), Decimal("0"), 1, None, Decimal("0"), 120, False)

    async def test_passes_the_what_ifs_through(self, projection):
        await handle_finance_planning(
            "projection", {"extra_monthly": "-50", "one_off": "800", "one_off_in": "3", "prepay": "500", "prepay_loan": "4", "months": "60", "series": "true"}, MagicMock(),
        )
        projection.project.assert_awaited_once_with(Decimal("-50"), Decimal("800"), 3, 4, Decimal("500"), 60, True)

    @pytest.mark.parametrize("arguments", [
        {"months": "6"}, {"months": "121"}, {"one_off_in": "0"}, {"one_off": "-1"}, {"prepay": "100"}, {"extra_monthly": "abc"},
    ])
    async def test_rejects_bad_values(self, projection, arguments):
        with pytest.raises(HTTPException) as exc:
            await handle_finance_planning("projection", arguments, MagicMock())
        assert exc.value.status_code == 400


class TestUpcomingAndWishlist:
    async def test_upcoming_defaults_to_six_months(self):
        with patch(f"{MODULE}.UpcomingService") as cls:
            cls.return_value.upcoming = AsyncMock(return_value=_model({"items": []}))

            assert await handle_finance_planning("upcoming", {}, MagicMock()) == {"items": []}
            cls.return_value.upcoming.assert_awaited_once_with(6)

    @pytest.mark.parametrize("months", ["0", "13"])
    async def test_upcoming_months_are_bounded(self, months):
        with pytest.raises(HTTPException) as exc:
            await handle_finance_planning("upcoming", {"months": months}, MagicMock())
        assert exc.value.status_code == 400

    async def test_wishlist_affordability(self):
        with patch(f"{MODULE}.AffordabilityService") as cls:
            cls.return_value.wishlist = AsyncMock(return_value=_model({"items": []}))

            assert await handle_finance_planning("wishlist_affordability", {}, MagicMock()) == {"items": []}
