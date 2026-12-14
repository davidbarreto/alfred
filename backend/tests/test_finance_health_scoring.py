from decimal import Decimal

import pytest

from app.features.finance.health import scoring
from app.features.finance.health.scoring import GoalFacts, HealthInputs, LoanFacts, interpolate

D = Decimal


def _inputs(**o) -> HealthInputs:
    base = dict(
        income=D("2000"), typical_expenses=D("1500"), surplus_recent=[D("300")] * 3, surplus_median=D("300"),
        savings_rate=D("0.15"), fixed_costs=D("600"), debt_payments=D("200"), buffer_balance=D("9000"),
        buffer_target=D("9000"), buffer_months=D("6"), budgets_total=0, budgets_within=0, months_with_data=12,
    )
    return HealthInputs(**{**base, **o})


def _codes(items):
    return [i.code for i in items]


class TestInterpolate:
    @pytest.mark.parametrize("x,expected", [
        (D("-1"), 0), (D("0"), 0), (D("0.05"), 40), (D("0.075"), 50), (D("0.10"), 60), (D("0.25"), 93), (D("0.5"), 100),
    ])
    def test_savings_rate_points(self, x, expected):
        assert interpolate(scoring.SAVINGS_RATE_POINTS, x) == expected

    def test_fixed_costs_fall_as_the_share_grows(self):
        assert interpolate(scoring.FIXED_COST_POINTS, D("0.2")) == 100
        assert interpolate(scoring.FIXED_COST_POINTS, D("0.5")) == 50
        assert interpolate(scoring.FIXED_COST_POINTS, D("0.9")) == 0


class TestScore:
    def test_no_data_has_no_score(self):
        empty = _inputs(income=None, savings_rate=None, buffer_target=None)
        assert scoring.score(empty) == (None, [])

    def test_weights_are_rebased_over_the_parts_that_exist(self):
        total, components = scoring.score(_inputs())
        assert {c.code for c in components} == {"savings_rate", "buffer", "fixed_costs"}
        assert sum(c.weight for c in components) in (99, 100, 101)
        assert 0 <= total <= 100

    def test_a_full_buffer_and_good_savings_score_high(self):
        total, _ = scoring.score(_inputs(savings_rate=D("0.3"), fixed_costs=D("400")))
        assert total == 100

    def test_an_empty_buffer_pulls_the_score_down(self):
        total, parts = scoring.score(_inputs(buffer_balance=D("0")))
        assert next(c for c in parts if c.code == "buffer").sub_score == 0
        assert total < 80

    def test_budget_adherence_and_goal_pace_count_when_present(self):
        goal = GoalFacts(1, "Trip", "save", D("100"), D("50"), D("40"), True)
        _, parts = scoring.score(_inputs(budgets_total=4, budgets_within=3, goals=[goal]))
        assert next(c for c in parts if c.code == "budget_adherence").sub_score == 75
        assert next(c for c in parts if c.code == "goal_pace").sub_score == 100

    def test_trend_is_relative_to_annual_income(self):
        _, parts = scoring.score(_inputs(net_worth_change_12m=D("-2400")))
        assert next(c for c in parts if c.code == "trend").sub_score == 20


class TestBufferWarnings:
    def test_under_one_month_is_critical(self):
        found = scoring.warnings(_inputs(buffer_balance=D("500"), buffer_months=D("0.3")))
        assert [(w.code, w.severity) for w in found if "emergency" in w.code] == [("no_emergency_fund", "critical")]

    def test_under_three_months_is_a_warning(self):
        found = scoring.warnings(_inputs(buffer_balance=D("3000"), buffer_months=D("2")))
        assert [(w.code, w.severity) for w in found if "emergency" in w.code] == [("low_emergency_fund", "warning")]

    def test_below_half_the_target_counts_even_above_three_months(self):
        found = scoring.warnings(_inputs(buffer_balance=D("4400"), buffer_months=D("3.5"), buffer_target=D("9000")))
        assert "low_emergency_fund" in _codes(found)

    def test_a_full_buffer_is_silent(self):
        assert not [w for w in scoring.warnings(_inputs()) if "emergency" in w.code]


class TestGoalWarnings:
    def test_goal_funded_before_the_buffer_is_critical_under_one_month(self):
        goal = GoalFacts(7, "Trip", "save", D("1000"), D("100"), None, None)
        found = scoring.warnings(_inputs(goals=[goal], buffer_balance=D("500"), buffer_months=D("0.3")))
        warning = next(w for w in found if w.code == "goal_before_buffer")
        assert warning.severity == "critical" and warning.goal_id == 7

    def test_goal_before_buffer_is_a_warning_when_buffer_is_over_one_month(self):
        goal = GoalFacts(7, "Trip", "save", D("1000"), D("100"), None, None)
        found = scoring.warnings(_inputs(goals=[goal], buffer_balance=D("4000"), buffer_months=D("2.6")))
        assert next(w for w in found if w.code == "goal_before_buffer").severity == "warning"

    def test_the_buffer_goal_itself_is_never_flagged(self):
        goal = GoalFacts(1, "Fund", "buffer", D("1000"), D("200"), None, None)
        assert "goal_before_buffer" not in _codes(scoring.warnings(_inputs(goals=[goal], buffer_balance=D("500"), buffer_months=D("2"))))

    def test_off_pace_needs_more_than_one_and_a_half_times_the_plan(self):
        slow = GoalFacts(1, "A", "save", D("1"), D("100"), D("151"), False)
        fine = GoalFacts(2, "B", "save", D("1"), D("100"), D("150"), True)
        found = [w for w in scoring.warnings(_inputs(goals=[slow, fine])) if w.code == "goal_off_pace"]
        assert [w.goal_id for w in found] == [1]

    def test_overcommitted_when_goals_need_more_than_the_surplus(self):
        goals = [GoalFacts(1, "A", "save", D("1"), None, D("200"), None), GoalFacts(2, "B", "save", D("1"), None, D("150"), None)]
        assert "goals_overcommitted" in _codes(scoring.warnings(_inputs(goals=goals, surplus_median=D("300"))))
        assert "goals_overcommitted" not in _codes(scoring.warnings(_inputs(goals=goals, surplus_median=D("400"))))


class TestFlowWarnings:
    def test_two_deficit_months_of_three_is_critical(self):
        found = scoring.warnings(_inputs(surplus_recent=[D("-50"), D("100"), D("-10")]))
        assert next(w for w in found if w.code == "spending_exceeds_income").severity == "critical"

    def test_one_deficit_month_is_fine(self):
        assert "spending_exceeds_income" not in _codes(scoring.warnings(_inputs(surplus_recent=[D("-50"), D("100"), D("10")])))

    def test_net_worth_drop_needs_to_exceed_half_a_month_of_expenses(self):
        assert "negative_trend" in _codes(scoring.warnings(_inputs(net_worth_change_6m=D("-800"))))
        assert "negative_trend" not in _codes(scoring.warnings(_inputs(net_worth_change_6m=D("-700"))))

    def test_lifestyle_creep_needs_ten_points_over_income_growth(self):
        assert "lifestyle_creep" in _codes(scoring.warnings(_inputs(income_growth_points=D("2"), spend_growth_points=D("12"))))
        assert "lifestyle_creep" not in _codes(scoring.warnings(_inputs(income_growth_points=D("2"), spend_growth_points=D("11.9"))))

    @pytest.mark.parametrize("fixed,expected", [(D("1000"), None), (D("1001"), "warning"), (D("1300"), "warning"), (D("1301"), "critical")])
    def test_fixed_cost_thresholds(self, fixed, expected):
        found = [w for w in scoring.warnings(_inputs(fixed_costs=fixed)) if w.code == "high_fixed_costs"]
        assert (found[0].severity if found else None) == expected

    @pytest.mark.parametrize("debt,expected", [(D("400"), None), (D("401"), "warning"), (D("700"), "warning"), (D("701"), "critical")])
    def test_debt_load_thresholds(self, debt, expected):
        found = [w for w in scoring.warnings(_inputs(debt_payments=debt)) if w.code == "debt_load"]
        assert (found[0].severity if found else None) == expected

    def test_a_category_over_budget_every_cycle_is_named(self):
        found = scoring.warnings(_inputs(always_over=["Restaurants"]))
        assert next(w for w in found if w.code == "budget_always_blown").title.startswith("'Restaurants'")

    def test_missing_months_lower_confidence(self):
        assert "low_confidence" in _codes(scoring.warnings(_inputs(missing_months=1)))
        assert "low_confidence" not in _codes(scoring.warnings(_inputs()))

    def test_critical_warnings_come_first(self):
        found = scoring.warnings(_inputs(missing_months=2, buffer_balance=D("100"), buffer_months=D("0.1")))
        assert found[0].severity == "critical" and found[-1].severity == "info"

    def test_a_calm_month_has_no_warnings(self):
        assert scoring.warnings(_inputs()) == []


class TestTips:
    def _loan(self, **o):
        base = dict(id=3, name="Car", rate=D("7.5"), balance=D("9000"), fee_percent=None, extra_monthly=D("100"), interest_saved=D("800"), months_saved=9)
        return LoanFacts(**{**base, **o})

    def test_prepay_is_offered_once_the_buffer_is_full_and_says_fee_unknown(self):
        tip = scoring.tips(_inputs(loans=[self._loan()]), set())[0]
        assert tip.code == "prepay_debt" and tip.loan_id == 3 and tip.estimated_gain == D("800.00")
        assert "fee is unknown" in tip.evidence

    def test_a_known_fee_is_shown(self):
        tip = scoring.tips(_inputs(loans=[self._loan(fee_percent=D("0.5"))]), set())[0]
        assert "fee is 0.5%" in tip.evidence

    def test_no_prepay_while_the_buffer_is_short(self):
        assert scoring.tips(_inputs(loans=[self._loan()], buffer_balance=D("100")), set()) == []

    def test_no_prepay_when_a_blocking_warning_is_critical(self):
        assert scoring.tips(_inputs(loans=[self._loan()]), {"spending_exceeds_income"}) == []

    def test_a_cheap_loan_is_not_worth_prepaying(self):
        assert scoring.tips(_inputs(loans=[self._loan(rate=D("3.9"))]), set()) == []

    def test_highest_rate_first(self):
        tips = scoring.tips(_inputs(loans=[self._loan(id=1, rate=D("5")), self._loan(id=2, rate=D("9"))]), set())
        assert [t.loan_id for t in tips] == [2, 1]

    def test_idle_cash_tip_is_capped_by_the_buffer_gap(self):
        tip = scoring.tips(_inputs(idle_cash=D("5000"), buffer_balance=D("8000")), set())[0]
        assert tip.code == "move_idle_cash" and tip.estimated_gain == D("1000.00")

    def test_budget_reset_sizes_the_yearly_gain(self):
        tip = scoring.tips(_inputs(under_budget=[("Clothes", D("40"))]), set())[0]
        assert tip.code == "budget_reset" and tip.estimated_gain == D("480.00")


class TestUpcomingNotCovered:
    def test_warns_when_the_known_spending_exceeds_three_months_of_surplus(self):
        found = scoring.warnings(_inputs(upcoming_priced=D("1200"), upcoming_labels=["Lisbon trip"]))

        warning = next(w for w in found if w.code == "upcoming_not_covered")
        assert warning.severity == "warning" and "Lisbon trip" in warning.evidence

    def test_quiet_when_the_surplus_covers_it_or_nothing_is_priced(self):
        assert "upcoming_not_covered" not in _codes(scoring.warnings(_inputs(upcoming_priced=D("900"))))
        assert "upcoming_not_covered" not in _codes(scoring.warnings(_inputs()))

    def test_a_negative_surplus_covers_nothing(self):
        found = scoring.warnings(_inputs(surplus_median=D("-100"), upcoming_priced=D("50")))

        assert "upcoming_not_covered" in _codes(found)
