from decimal import Decimal

from app.features.finance.projection import simulation as sim
from app.features.finance.projection.simulation import Scenario, SimGoal, SimInputs, SimLoan

D = Decimal


def _scenario(name="plan", income="2000", variable="1000", inflation="0", growth="0", plans=True):
    return Scenario(name, D(income), D(variable), D(inflation), D(growth), plans)


def _inputs(**o):
    base = dict(
        buffer=D("0"), typical_expenses=D("1500"), buffer_months=3, buffer_fixed_target=None,
        recurring=[D("500")] * 12, installments=[D("0")] * 12,
    )
    return SimInputs(**{**base, **o})


def _buffer_goal(plan=None):
    return SimGoal(1, "Fund", "buffer", 1, D("0"), None, plan)


class TestBuffer:
    def test_ladder_fills_the_buffer_with_the_whole_surplus(self):
        # Surplus 500 a month: one month of expenses (1500) after 3 months, three months (4500) after 9.
        result = sim.run(_inputs(), _scenario("current", plans=False), 24)
        assert result.reached["buffer_1"] == 3 and result.reached["buffer_target"] == 9

    def test_plan_mode_uses_only_the_planned_amount(self):
        result = sim.run(_inputs(goals=[_buffer_goal(D("250"))]), _scenario(), 36)
        assert result.reached["buffer_1"] == 6 and result.reached["buffer_target"] == 18

    def test_a_plan_is_capped_by_the_surplus(self):
        result = sim.run(_inputs(goals=[_buffer_goal(D("900"))]), _scenario(), 24)
        assert result.reached["buffer_target"] == 9  # 500 a month is all there is

    def test_already_reached_is_month_zero(self):
        result = sim.run(_inputs(buffer=D("5000")), _scenario("current", plans=False), 6)
        assert result.reached["buffer_1"] == 0 and result.reached["buffer_target"] == 0

    def test_a_deficit_draws_the_buffer_down(self):
        result = sim.run(_inputs(buffer=D("1000")), _scenario(variable="1700"), 3)
        assert [round(b) for _, b, _ in result.series] == [800, 600, 400]

    def test_not_reached_in_the_horizon_is_none(self):
        assert sim.run(_inputs(), _scenario(variable="1500"), 24).reached["buffer_1"] is None

    def test_a_fixed_target_replaces_months(self):
        result = sim.run(_inputs(buffer_fixed_target=D("1000")), _scenario("current", plans=False), 12)
        assert result.reached["buffer_target"] == 2


class TestPricesAndIncome:
    def test_inflation_makes_the_surplus_shrink(self):
        flat = sim.run(_inputs(), _scenario("current", plans=False), 60).reached["buffer_target"]
        inflated = sim.run(_inputs(), _scenario("current", inflation="5", plans=False), 60).reached["buffer_target"]
        assert inflated is None or inflated > flat

    def test_income_growth_helps(self):
        flat = sim.run(_inputs(), _scenario("current", inflation="3", plans=False), 60).reached["buffer_target"]
        grown = sim.run(_inputs(), _scenario("current", inflation="3", growth="3", plans=False), 60).reached["buffer_target"]
        assert grown is not None and (flat is None or grown <= flat)


class TestLoans:
    def _loan(self, balance="1200", rate="0", payment="100"):
        return SimLoan(7, "Car", D(balance), D(rate), D(payment))

    def test_a_loan_ends_when_its_balance_is_paid(self):
        result = sim.run(_inputs(loans=[self._loan()]), _scenario(), 24)
        assert result.reached["loan:7"] == 12 and result.reached["debt_free"] == 12

    def test_interest_makes_it_last_longer(self):
        assert sim.run(_inputs(loans=[self._loan(rate="12")]), _scenario(), 36).reached["loan:7"] > 12

    def test_the_ladder_prepays_a_loan_at_four_percent_or_more(self):
        inputs = _inputs(loans=[self._loan(rate="8")], buffer=D("9000"))
        ladder = sim.run(inputs, _scenario("current", plans=False), 36).reached["loan:7"]
        plain = sim.run(inputs, _scenario(), 36).reached["loan:7"]
        assert ladder < plain

    def test_the_ladder_leaves_a_cheap_loan_alone(self):
        inputs = _inputs(loans=[self._loan(rate="2")], buffer=D("9000"))
        assert sim.run(inputs, _scenario("current", plans=False), 36).reached["loan:7"] == sim.run(inputs, _scenario(), 36).reached["loan:7"]

    def test_a_pay_off_goal_plan_is_an_extra_payment(self):
        goal = SimGoal(2, "Clear car", "pay_off", 2, D("0"), None, D("300"), loan_id=7)
        faster = sim.run(_inputs(loans=[self._loan()], goals=[goal]), _scenario(), 24).reached["loan:7"]
        assert faster < 12

    def test_a_prepay_what_if_shortens_the_loan_and_costs_cash_now(self):
        result = sim.run(_inputs(loans=[self._loan()], prepay=(7, D("600"))), _scenario(variable="1500"), 24)
        assert result.reached["loan:7"] == 6 and result.series[0][1] < 0 + 1  # the lump is spent in month 1


class TestGoalsAndWhatIfs:
    def _goal(self, plan="100"):
        return SimGoal(3, "Trip", "save", 2, D("0"), D("1000"), D(plan))

    def test_a_savings_goal_is_reached_after_target_over_plan_months(self):
        assert sim.run(_inputs(goals=[self._goal()]), _scenario(), 24).reached["goal:3"] == 10

    def test_a_one_off_purchase_delays_the_buffer(self):
        base = sim.run(_inputs(), _scenario("current", plans=False), 24).reached["buffer_1"]
        bought = sim.run(_inputs(one_offs=[(1, D("500"))]), _scenario("current", plans=False), 24).reached["buffer_1"]
        assert bought == base + 1

    def test_an_extra_monthly_amount_speeds_things_up(self):
        base = sim.run(_inputs(), _scenario("current", plans=False), 24).reached["buffer_1"]
        faster = sim.run(_inputs(extra_monthly=D("500")), _scenario("current", plans=False), 24).reached["buffer_1"]
        assert faster < base

    def test_installments_end_and_free_the_money(self):
        inputs = _inputs(installments=[D("300")] * 4 + [D("0")] * 8, buffer_fixed_target=D("3000"))
        slow = sim.run(_inputs(installments=[D("300")] * 12, buffer_fixed_target=D("3000")), _scenario("current", plans=False), 24)
        fast = sim.run(inputs, _scenario("current", plans=False), 24)
        assert fast.reached["buffer_target"] < slow.reached["buffer_target"]


def test_milestone_codes_cover_buffer_loans_and_goals():
    inputs = _inputs(loans=[SimLoan(7, "Car", D("100"), D("5"), D("50"))], goals=[SimGoal(3, "Trip", "save", 1, D("0"), D("10"), None)])
    assert sim.milestone_codes(inputs) == ["buffer_1", "buffer_target", "loan:7", "debt_free", "goal:3"]
