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

        assert mock_api["get"].await_args_list[0].args == ("/finance/goals",)
        assert mock_api["get"].await_args_list[0].kwargs["params"] is None
        assert mock_api["get"].await_args_list[1].kwargs["params"] == {"status": "all"}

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

        assert mock_api["get"].await_args.kwargs["params"] == {"status": "closed"}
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
