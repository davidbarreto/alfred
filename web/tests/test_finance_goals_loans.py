import pytest


def _goal(**kwargs):
    goal = {
        "id": 1, "name": "Emergency fund", "kind": "buffer", "target_amount": None, "target_date": None,
        "account_id": None, "loan_id": None, "priority": 100, "status": "active", "notes": None,
        "current_amount": "500.00", "target": "6000.00", "progress_percent": "8.33", "gap": "5500.00",
        "months_covered": "0.50", "next_stage_months": 1, "next_stage_amount": "1000.00",
        "plan": {"id": 1, "goal_id": 1, "monthly_contribution": "150.00", "assumptions": None, "active": True, "created_at": "2026-12-01T10:00:00"},
        "projected_date": "2030-01-20", "on_track": None, "loan_balance_left": None, "detail_links": {},
    }
    goal.update(kwargs)
    return goal


def _loan(**kwargs):
    loan = {
        "id": 4, "name": "Car", "lender": "Some Bank", "principal": "10000.00", "annual_rate": "9.500", "apr": None,
        "start_date": "2026-01-15", "term_months": 60, "monthly_payment": "210.50", "early_repayment_fee_percent": None,
        "status": "active", "notes": None, "balance_left": None, "balance_as_of": "2026-11-01",
        "payment_recurring_id": None, "payment_category_id": 7, "payment_merchant_pattern": None,
        "as_of": "2026-12-13", "computed_balance_left": "8000.00", "principal_repaid": "2000.00",
        "progress_percent": "20.00", "next_payment_date": "2027-01-15", "next_payment_interest": "60.00",
        "next_payment_principal": "150.50", "payoff_date": "2031-01-15", "payments_remaining": 49,
        "interest_remaining": "2300.00", "never_paid_off": False,
    }
    loan.update(kwargs)
    return loan


def _params_of(mock_api, path):
    """The params of every GET to `path`, in call order."""
    return [call.kwargs.get("params") for call in mock_api["get"].await_args_list if call.args[0] == path]


def _routes(mock_api, **by_path):
    """Answer each GET by its path; unknown paths answer an empty list."""
    async def get(path, params=None, **_):
        value = by_path.get(path, [])
        if isinstance(value, Exception):
            raise value
        return value
    mock_api["get"].side_effect = get


class TestGoalsPage:
    def test_lists_goals_with_progress(self, client, mock_api):
        mock_api["get"].return_value = [_goal(), _goal(id=2, name="Holiday", kind="save", account_id=3, current_amount="100", target="400", progress_percent="25", months_covered=None, plan=None, projected_date=None, on_track=False, target_date="2027-06-01")]

        html = client.get("/finance/goals").text

        assert "Emergency fund" in html and "Holiday" in html
        assert "0.5 months of expenses covered" in html
        assert "next stage: 1 month" in html
        assert "plan: €150.00 a month" in html
        assert "no plan yet" in html and "behind: target Jun 2027" in html
        # Numbers link to their source.
        assert 'href="/finance/accounts"' in html and 'href="/finance/transactions?account_id=3"' in html

    def test_active_goals_by_default_and_all_on_request(self, client, mock_api):
        mock_api["get"].return_value = []

        client.get("/finance/goals")
        client.get("/finance/goals?status=all")

        assert _params_of(mock_api, "/finance/goals") == [None, {"status": "all"}]

    def test_empty_state(self, client, mock_api):
        mock_api["get"].return_value = []

        assert "No goals yet" in client.get("/finance/goals").text

    def test_backend_down(self, client, mock_api):
        import httpx

        mock_api["get"].side_effect = httpx.ConnectError("down")

        assert "Goals could not be loaded" in client.get("/finance/goals").text

    def test_pay_off_goal_links_to_its_loan(self, client, mock_api):
        mock_api["get"].return_value = [_goal(kind="pay_off", loan_id=4, name="Clear the car", current_amount="2000", target="10000", progress_percent="20", months_covered=None, next_stage_months=None)]

        html = client.get("/finance/goals").text

        assert 'href="/finance/loans#loan-4"' in html and "repaid of €10,000.00" in html


class TestLoansPage:
    def test_shows_the_computed_figures(self, client, mock_api):
        mock_api["get"].return_value = [_loan()]

        html = client.get("/finance/loans").text

        assert 'id="loan-4"' in html and "Car" in html and "9.5% a year" in html
        assert "€8,000.00" in html and "€2,300.00" in html and "49 payments left" in html
        assert "Jan 2031" in html and "15 Jan 2027" in html
        assert "statement of 01 Nov 2026" in html
        assert "Early-repayment fee unknown" in html
        # The repaid amount links to the transactions that pay the loan.
        assert 'href="/finance/transactions?category_id=7"' in html

    def test_merchant_text_links_to_a_search(self, client, mock_api):
        mock_api["get"].return_value = [_loan(payment_category_id=None, payment_merchant_pattern="car loan")]

        assert 'href="/finance/transactions?search=car+loan"' in client.get("/finance/loans").text

    def test_no_link_without_a_payment_rule(self, client, mock_api):
        mock_api["get"].return_value = [_loan(payment_category_id=None)]

        assert "/finance/transactions?" not in client.get("/finance/loans").text

    def test_known_fee_hides_the_hint_and_a_loan_that_never_ends_warns(self, client, mock_api):
        mock_api["get"].return_value = [_loan(early_repayment_fee_percent="0.50", never_paid_off=True, payoff_date=None, interest_remaining=None, payments_remaining=None)]

        html = client.get("/finance/loans").text

        assert "Early-repayment fee unknown" not in html
        assert "would never be paid off" in html

    def test_status_filter(self, client, mock_api):
        mock_api["get"].return_value = []

        html = client.get("/finance/loans?status=closed").text

        assert {"status": "closed"} in _params_of(mock_api, "/finance/loans")
        assert "No closed loans" in html

    def test_backend_down(self, client, mock_api):
        import httpx

        mock_api["get"].side_effect = httpx.ConnectError("down")

        assert "Loans could not be loaded" in client.get("/finance/loans").text


class TestDashboardGoalsCard:
    @pytest.fixture
    def dashboard(self, client, mock_api):
        def load(goals):
            async def fake_get(path, params=None):
                return goals if path == "/finance/goals" else ([] if path != "/finance/transactions/report" else None)

            mock_api["get"].side_effect = fake_get
            return client.get("/finance/").text

        return load

    def test_card_shows_the_first_five_and_links_to_the_rest(self, dashboard):
        html = dashboard([_goal(id=i, name=f"Goal {i}") for i in range(1, 8)])

        assert "Goal 5" in html and "Goal 6" not in html
        assert 'href="/finance/goals"' in html and "See all 7" in html

    def test_no_card_without_goals(self, dashboard):
        assert 'Goals</h2>' not in dashboard([])

    def test_nav_links_to_goals_and_loans(self, dashboard):
        html = dashboard([])

        assert 'href="/finance/goals"' in html and 'href="/finance/loans"' in html


_PLAN = {"id": 2, "goal_id": 1, "monthly_contribution": "200.00", "assumptions": "From the January pay", "active": True, "created_at": "2026-12-01T10:00:00"}
_OLD_PLAN = {**_PLAN, "id": 1, "monthly_contribution": "100.00", "assumptions": None, "active": False}


class TestGoalPage:
    def test_shows_progress_details_and_plan_history(self, client, mock_api):
        _routes(mock_api, **{"/finance/goals/1": _goal(), "/finance/goals/1/plans": [_PLAN, _OLD_PLAN]})

        html = client.get("/finance/goals/1").text

        assert "Emergency fund" in html and "Still to go" in html and "€5,500.00" in html
        assert "€200.00 a month" in html and "· active" in html and "From the January pay" in html
        assert "€100.00 a month" in html
        assert "See all" not in html
        assert 'data-method="PATCH"' in html and 'action="/finance/goals/1"' in html
        assert 'action="/finance/goals/1/plan"' in html and 'data-method="PUT"' in html

    def test_plan_history_is_capped_with_a_link_to_the_rest(self, client, mock_api):
        plans = [{**_OLD_PLAN, "id": n} for n in range(8)]
        _routes(mock_api, **{"/finance/goals/1": _goal(), "/finance/goals/1/plans": plans})

        html = client.get("/finance/goals/1").text

        assert html.count("€100.00 a month") == 5
        assert 'href="/finance/goals/1/plans"' in html and "See all 8" in html

    def test_pay_off_goal_links_to_its_loan(self, client, mock_api):
        _routes(mock_api, **{"/finance/goals/1": _goal(kind="pay_off", loan_id=4, loan_balance_left="8000.00", plan=None), "/finance/goals/1/plans": []})

        html = client.get("/finance/goals/1").text

        assert 'href="/finance/loans/4"' in html and "€8,000.00 left" in html
        assert "No plan yet" in html and "Set plan" in html

    def test_unknown_goal_is_a_404(self, client, mock_api):
        import httpx

        mock_api["get"].side_effect = httpx.ConnectError("down")

        assert client.get("/finance/goals/9").status_code == 404

    def test_plans_page_lists_every_plan(self, client, mock_api):
        _routes(mock_api, **{"/finance/goals/1": _goal(), "/finance/goals/1/plans": [_PLAN, _OLD_PLAN]})

        html = client.get("/finance/goals/1/plans").text

        assert "€200.00 a month" in html and "€100.00 a month" in html


class TestGoalWrites:
    def test_create_forwards_the_body(self, client, mock_api):
        mock_api["post"].return_value = {"id": 7}

        response = client.post("/finance/goals", json={"name": "Trip", "kind": "save", "account_id": 3, "target_amount": 500})

        assert response.status_code == 200 and response.json() == {"id": 7}
        mock_api["post"].assert_awaited_once_with("/finance/goals", json={"name": "Trip", "kind": "save", "account_id": 3, "target_amount": 500})

    def test_update_and_plan_forward(self, client, mock_api):
        mock_api["patch"].return_value = {"id": 1}
        mock_api["put"].return_value = {"id": 2}

        client.patch("/finance/goals/1", json={"target_date": None})
        client.put("/finance/goals/1/plan", json={"monthly_contribution": 150})

        mock_api["patch"].assert_awaited_once_with("/finance/goals/1", json={"target_date": None})
        mock_api["put"].assert_awaited_once_with("/finance/goals/1/plan", json={"monthly_contribution": 150})

    def test_backend_error_is_relayed(self, client, mock_api):
        import httpx

        request = httpx.Request("POST", "http://api/finance/goals")
        mock_api["post"].side_effect = httpx.HTTPStatusError("bad", request=request, response=httpx.Response(422, json={"detail": "a pay_off goal needs loan_id"}, request=request))

        response = client.post("/finance/goals", json={"name": "x", "kind": "pay_off"})

        assert response.status_code == 422 and response.json() == {"error": "a pay_off goal needs loan_id"}

    def test_goals_page_offers_the_new_goal_form(self, client, mock_api):
        _routes(mock_api, **{"/finance/goals": [_goal()], "/finance/accounts": [{"id": 3, "name": "Savings"}], "/finance/loans": [_loan()]})

        html = client.get("/finance/goals").text

        assert 'id="goal-new-dialog"' in html and 'data-method="POST"' in html
        assert '<option value="3"' in html and "Savings" in html and "Car" in html
        assert 'href="/finance/goals/1"' in html


_CHART = {
    "loan_id": 4, "as_of": "2026-12-13", "extra_monthly": "0", "lump": "0", "balance_now": "8000.00", "never_paid_off": False,
    "points": [
        {"due": "2027-01-15", "interest": "60.00", "principal": "150.50", "balance_after": "7849.50"},
        {"due": "2027-02-15", "interest": "59.00", "principal": "151.50", "balance_after": "7698.00"},
    ],
}
_WHAT_IF = {
    "loan_id": 4, "extra_monthly": "100", "lump": "0", "months_saved": 5, "interest_saved": "320.00",
    "new_payoff_date": "2030-08-15", "fee": "0.00", "net_saving": "320.00", "fee_known": True,
}


class TestLoanPage:
    def test_shows_figures_chart_and_edit_form(self, client, mock_api):
        _routes(mock_api, **{"/finance/loans/4": _loan(), "/finance/loans/4/schedule": _CHART, "/finance/goals": [_goal(id=3, name="Clear the car", kind="pay_off", loan_id=4), _goal(id=5, loan_id=None)]})

        html = client.get("/finance/loans/4").text

        assert "€8,000.00" in html and "€2,300.00" in html
        assert 'id="loan-chart"' in html and "7849.5" in html
        assert 'action="/finance/loans/4"' in html and 'data-method="PATCH"' in html
        assert 'href="/finance/transactions?category_id=7"' in html
        assert "Clear the car" in html and 'href="/finance/goals/3"' in html
        assert "Early-repayment fee unknown" in html

    def test_no_chart_for_a_loan_that_never_ends(self, client, mock_api):
        _routes(mock_api, **{"/finance/loans/4": _loan(never_paid_off=True), "/finance/loans/4/schedule": {**_CHART, "points": [], "never_paid_off": True}})

        html = client.get("/finance/loans/4").text

        assert 'id="loan-chart"' not in html and "would never be paid off" in html

    def test_unknown_loan_is_a_404(self, client, mock_api):
        import httpx

        mock_api["get"].side_effect = httpx.ConnectError("down")

        assert client.get("/finance/loans/9").status_code == 404

    def test_scenario_passes_the_inputs_and_returns_what_if_and_chart(self, client, mock_api):
        _routes(mock_api, **{"/finance/loans/4/what-if": _WHAT_IF, "/finance/loans/4/schedule": _CHART})

        data = client.get("/finance/loans/4/scenario?extra_monthly=100&lump=").json()

        assert data["what_if"]["months_saved"] == 5
        assert data["chart"]["balance"] == [7849.5, 7698.0] and data["chart"]["labels"] == ["2027-01-15", "2027-02-15"]
        assert _params_of(mock_api, "/finance/loans/4/what-if") == [{"extra_monthly": "100"}]

    def test_scenario_failure_is_a_502(self, client, mock_api):
        import httpx

        mock_api["get"].side_effect = httpx.ConnectError("down")

        response = client.get("/finance/loans/4/scenario?lump=500")

        assert response.status_code == 502 and "error" in response.json()


class TestLoanWrites:
    def test_create_and_update_forward(self, client, mock_api):
        mock_api["post"].return_value = {"id": 8}
        mock_api["patch"].return_value = {"id": 4}

        client.post("/finance/loans", json={"name": "Bike", "principal": 900})
        client.patch("/finance/loans/4", json={"balance_left": None, "balance_as_of": None})

        mock_api["post"].assert_awaited_once_with("/finance/loans", json={"name": "Bike", "principal": 900})
        mock_api["patch"].assert_awaited_once_with("/finance/loans/4", json={"balance_left": None, "balance_as_of": None})

    def test_loans_page_offers_the_new_loan_form_and_links_each_loan(self, client, mock_api):
        _routes(mock_api, **{"/finance/loans": [_loan()], "/finance/categories": [{"id": 7, "name": "Car loan"}]})

        html = client.get("/finance/loans").text

        assert 'id="loan-new-dialog"' in html and 'data-method="POST"' in html
        assert '<option value="7"' in html and "Car loan" in html
        assert 'href="/finance/loans/4"' in html
