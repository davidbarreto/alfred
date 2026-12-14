"""The health score, warnings and tips as pure functions of a `HealthInputs`.

Every threshold lives in this file (the plan's defaults, to be checked against real numbers) so a change is one edit
and the tests pin it. Nothing here touches the database: `service.py` gathers the inputs.
"""
import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.features.finance.health.schemas import HealthComponent, HealthTip, HealthWarning

D = Decimal
_CENT = D("0.01")

# Score parts and their default weights (sum 100; parts without data are skipped and the rest re-weighted).
WEIGHTS = {"savings_rate": 25, "buffer": 20, "budget_adherence": 15, "fixed_costs": 15, "trend": 15, "goal_pace": 10}
# (value, sub-score) points, interpolated between; outside the ends the end score holds.
SAVINGS_RATE_POINTS = ((D("0"), 0), (D("0.05"), 40), (D("0.10"), 60), (D("0.20"), 85), (D("0.30"), 100))
FIXED_COST_POINTS = ((D("0.30"), 100), (D("0.50"), 50), (D("0.65"), 20), (D("0.80"), 0))
TREND_POINTS = ((D("-0.20"), 0), (D("-0.10"), 20), (D("0"), 60), (D("0.10"), 100))  # change / annual income

NO_BUFFER_MONTHS = D("1")
LOW_BUFFER_MONTHS = D("3")
OFF_PACE_FACTOR = D("1.5")
FIXED_COSTS_WARNING, FIXED_COSTS_CRITICAL = D("0.50"), D("0.65")
DEBT_LOAD_WARNING, DEBT_LOAD_CRITICAL = D("0.20"), D("0.35")
LIFESTYLE_CREEP_POINTS = D("10")
NEGATIVE_TREND_MONTHS_OF_EXPENSES = D("0.5")
BUDGET_ALWAYS_BLOWN_CYCLES = 3
BUDGET_RESET_USED_SHARE = D("0.7")
IDLE_CASH_MONTHS = D("2")
PREPAY_MIN_RATE = D("4")
LOW_CONFIDENCE_MISSING_MONTHS = 1
UPCOMING_MONTHS = 3


def money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def interpolate(points: tuple[tuple[Decimal, int], ...], x: Decimal) -> int:
    """The sub-score at `x`, linear between the points; the first and last scores hold beyond the ends."""
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return math.floor(y0 + (y1 - y0) * float((x - x0) / (x1 - x0)) + 0.5)
    return points[-1][1]


@dataclass
class GoalFacts:
    id: int
    name: str
    kind: str
    gap: Decimal | None
    plan_monthly: Decimal | None
    needed_monthly: Decimal | None
    on_track: bool | None


@dataclass
class LoanFacts:
    id: int
    name: str
    rate: Decimal
    balance: Decimal
    fee_percent: Decimal | None
    extra_monthly: Decimal | None = None
    interest_saved: Decimal | None = None
    months_saved: int | None = None


@dataclass
class HealthInputs:
    income: Decimal | None
    typical_expenses: Decimal | None
    surplus_recent: list[Decimal]  # the last (up to) 3 complete months, oldest first
    surplus_median: Decimal | None
    savings_rate: Decimal | None  # fraction of income over the trailing months
    fixed_costs: Decimal
    debt_payments: Decimal
    buffer_balance: Decimal
    buffer_target: Decimal | None
    buffer_months: Decimal | None
    budgets_total: int
    budgets_within: int
    always_over: list[str] = field(default_factory=list)
    under_budget: list[tuple[str, Decimal]] = field(default_factory=list)  # (category, amount that could move)
    net_worth_change_6m: Decimal | None = None
    net_worth_change_12m: Decimal | None = None
    income_growth_points: Decimal | None = None  # percent growth, latest 6 months vs the 6 before
    spend_growth_points: Decimal | None = None
    goals: list[GoalFacts] = field(default_factory=list)
    loans: list[LoanFacts] = field(default_factory=list)
    idle_cash: Decimal = D("0")
    missing_months: int = 0
    months_with_data: int = 0
    upcoming_priced: Decimal = D("0")  # known priced spending in the next UPCOMING_MONTHS months
    upcoming_labels: list[str] = field(default_factory=list)


def _share(part: Decimal, income: Decimal | None) -> Decimal | None:
    return part / income if income and income > 0 else None


def fixed_cost_share(inputs: HealthInputs) -> Decimal | None:
    return _share(inputs.fixed_costs, inputs.income)


def debt_share(inputs: HealthInputs) -> Decimal | None:
    return _share(inputs.debt_payments, inputs.income)


def _pct(value: Decimal) -> str:
    return f"{(value * 100).quantize(D('0.1'))}%"


def _eur(value: Decimal) -> str:
    return f"€{money(value):,.2f}"


def score(inputs: HealthInputs) -> tuple[int | None, list[HealthComponent]]:
    """Weighted 0-100 score and its parts. A part with no data is left out and the others re-weighted."""
    parts: list[tuple[str, str, str, int]] = []
    if inputs.savings_rate is not None:
        parts.append(("savings_rate", "Savings rate", _pct(inputs.savings_rate), interpolate(SAVINGS_RATE_POINTS, inputs.savings_rate)))
    if inputs.buffer_target:
        ratio = max(min(inputs.buffer_balance / inputs.buffer_target, D(1)), D(0))
        parts.append(("buffer", "Emergency buffer", _pct(inputs.buffer_balance / inputs.buffer_target) + " of target", round(ratio * 100)))
    if inputs.budgets_total:
        share = D(inputs.budgets_within) / inputs.budgets_total
        parts.append(("budget_adherence", "Budget adherence", f"{inputs.budgets_within} of {inputs.budgets_total} within target", round(share * 100)))
    fixed = fixed_cost_share(inputs)
    if fixed is not None:
        parts.append(("fixed_costs", "Fixed-cost load", _pct(fixed) + " of income", interpolate(FIXED_COST_POINTS, fixed)))
    if inputs.net_worth_change_12m is not None and inputs.income:
        relative = inputs.net_worth_change_12m / (inputs.income * 12)
        parts.append(("trend", "Net worth trend", f"{_eur(inputs.net_worth_change_12m)} over 12 months", interpolate(TREND_POINTS, relative)))
    tracked = [g for g in inputs.goals if g.on_track is not None]
    if tracked:
        on_track = sum(1 for g in tracked if g.on_track)
        parts.append(("goal_pace", "Goal pace", f"{on_track} of {len(tracked)} on track", round(100 * on_track / len(tracked))))
    if not parts:
        return None, []
    total_weight = sum(WEIGHTS[code] for code, *_ in parts)
    # Weights are re-based to sum 100 over the parts that exist; the component shows the re-based weight.
    components = [
        HealthComponent(code=code, label=label, value=value, sub_score=sub, weight=round(WEIGHTS[code] * 100 / total_weight))
        for code, label, value, sub in parts
    ]
    result = sum(WEIGHTS[c.code] * c.sub_score for c in components) / sum(WEIGHTS[c.code] for c in components)
    return round(result), components


def warnings(inputs: HealthInputs) -> list[HealthWarning]:
    found: list[HealthWarning] = []
    found += _buffer_warnings(inputs)
    found += _goal_warnings(inputs)
    found += _flow_warnings(inputs)
    found += _budget_warnings(inputs)
    found += _upcoming_warnings(inputs)
    if inputs.missing_months >= LOW_CONFIDENCE_MISSING_MONTHS or inputs.months_with_data < 3:
        found.append(HealthWarning(
            code="low_confidence", severity="info", title="Not enough clean data to trust every number",
            evidence=f"{inputs.missing_months} month(s) without imported transactions in the last 6; "
                     f"{inputs.months_with_data} month(s) of expenses.",
            suggestion="Import the missing statements before relying on the score.",
        ))
    order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(found, key=lambda w: order[w.severity])


def _upcoming_warnings(inputs: HealthInputs) -> list[HealthWarning]:
    if inputs.upcoming_priced <= 0 or inputs.surplus_median is None:
        return []
    covered = max(inputs.surplus_median, D(0)) * UPCOMING_MONTHS
    if inputs.upcoming_priced <= covered:
        return []
    return [HealthWarning(
        code="upcoming_not_covered", severity="warning", title="Known upcoming spending is more than the surplus covers",
        evidence=f"{_eur(inputs.upcoming_priced)} of estimated spending in the next {UPCOMING_MONTHS} months "
                 f"({', '.join(inputs.upcoming_labels)}) against about {_eur(covered)} of surplus over the same months.",
        suggestion="Set money aside for it now, move something in the plan, or lower the budget for it.",
    )]


def _buffer_warnings(inputs: HealthInputs) -> list[HealthWarning]:
    months = inputs.buffer_months
    if months is None:
        return []
    evidence = f"The emergency fund holds {_eur(inputs.buffer_balance)}, about {months} month(s) of expenses."
    if months < NO_BUFFER_MONTHS:
        return [HealthWarning(
            code="no_emergency_fund", severity="critical", title="No emergency fund yet", evidence=evidence,
            suggestion="First target: one month of expenses, before any other goal.",
        )]
    below_half = inputs.buffer_target is not None and inputs.buffer_balance < inputs.buffer_target / 2
    if months < LOW_BUFFER_MONTHS or below_half:
        return [HealthWarning(
            code="low_emergency_fund", severity="warning", title="The emergency fund is thin", evidence=evidence,
            suggestion="Keep building it toward the target before taking on new goals or prepaying debt.",
        )]
    return []


def _goal_warnings(inputs: HealthInputs) -> list[HealthWarning]:
    found: list[HealthWarning] = []
    buffer_short = inputs.buffer_target is not None and inputs.buffer_balance < inputs.buffer_target
    for goal in inputs.goals:
        if goal.kind != "buffer" and buffer_short and goal.plan_monthly and goal.plan_monthly > 0:
            critical = inputs.buffer_months is not None and inputs.buffer_months < NO_BUFFER_MONTHS
            found.append(HealthWarning(
                code="goal_before_buffer", severity="critical" if critical else "warning",
                title=f"'{goal.name}' is being funded before the emergency fund is full",
                evidence=f"Plan: {_eur(goal.plan_monthly)}/month while the buffer is at {_eur(inputs.buffer_balance)} "
                         f"of {_eur(inputs.buffer_target or D(0))}.",
                suggestion="Fill the buffer first, or split the monthly amount between the two.", goal_id=goal.id,
            ))
        if goal.plan_monthly and goal.needed_monthly and goal.needed_monthly > goal.plan_monthly * OFF_PACE_FACTOR:
            found.append(HealthWarning(
                code="goal_off_pace", severity="warning", title=f"'{goal.name}' will miss its date at the planned pace",
                evidence=f"It needs {_eur(goal.needed_monthly)}/month to reach the target date; the plan puts in {_eur(goal.plan_monthly)}.",
                suggestion="Raise the contribution, move the date or lower the target.", goal_id=goal.id,
            ))
    needed = sum((g.needed_monthly for g in inputs.goals if g.kind != "buffer" and g.needed_monthly), D(0))
    if needed > 0 and inputs.surplus_median is not None and needed > max(inputs.surplus_median, D(0)):
        found.append(HealthWarning(
            code="goals_overcommitted", severity="warning", title="The goals need more than the monthly surplus",
            evidence=f"Goals need {_eur(needed)}/month to hit their dates; the typical surplus is {_eur(max(inputs.surplus_median, D(0)))}.",
            suggestion="Rank the goals: drop, delay or shrink the lowest priority one.",
        ))
    return found


def _flow_warnings(inputs: HealthInputs) -> list[HealthWarning]:
    found: list[HealthWarning] = []
    recent = inputs.surplus_recent
    if len(recent) >= 3 and sum(1 for s in recent[-3:] if s < 0) >= 2:
        found.append(HealthWarning(
            code="spending_exceeds_income", severity="critical", title="Spending was above income in 2 of the last 3 months",
            evidence="Monthly surplus, oldest first: " + ", ".join(_eur(s) for s in recent[-3:]) + ".",
            suggestion="Find the categories that grew before anything else: a deficit eats the buffer.",
        ))
    if inputs.net_worth_change_6m is not None and inputs.typical_expenses:
        if inputs.net_worth_change_6m < -inputs.typical_expenses * NEGATIVE_TREND_MONTHS_OF_EXPENSES:
            found.append(HealthWarning(
                code="negative_trend", severity="warning", title="Net worth fell over the last 6 months",
                evidence=f"Net worth changed by {_eur(inputs.net_worth_change_6m)} in 6 months.",
                suggestion="Check whether a planned trip or goal spend explains it; if not, look at the deficit months.",
            ))
    if inputs.income_growth_points is not None and inputs.spend_growth_points is not None:
        gap = inputs.spend_growth_points - inputs.income_growth_points
        if gap >= LIFESTYLE_CREEP_POINTS:
            found.append(HealthWarning(
                code="lifestyle_creep", severity="warning", title="Spending is growing faster than income",
                evidence=f"Spend grew {inputs.spend_growth_points}% and income {inputs.income_growth_points}% (latest 6 months vs the 6 before).",
                suggestion="Look at which categories grew and whether it is a one-off.",
            ))
    fixed = fixed_cost_share(inputs)
    if fixed is not None and fixed > FIXED_COSTS_WARNING:
        found.append(HealthWarning(
            code="high_fixed_costs", severity="critical" if fixed > FIXED_COSTS_CRITICAL else "warning",
            title="Fixed costs take a large share of income",
            evidence=f"Recurring bills, installments and loan payments are {_eur(inputs.fixed_costs)}/month, {_pct(fixed)} of income.",
            suggestion="Review the recurring list for charges to cancel or renegotiate.",
        ))
    debt = debt_share(inputs)
    if debt is not None and debt > DEBT_LOAD_WARNING:
        found.append(HealthWarning(
            code="debt_load", severity="critical" if debt > DEBT_LOAD_CRITICAL else "warning",
            title="Debt payments take a large share of income",
            evidence=f"Installments and loan payments are {_eur(inputs.debt_payments)}/month, {_pct(debt)} of income.",
            suggestion="Avoid new instalments; prepaying the costliest debt comes after the buffer.",
        ))
    return found


def _budget_warnings(inputs: HealthInputs) -> list[HealthWarning]:
    return [
        HealthWarning(
            code="budget_always_blown", severity="warning", title=f"'{name}' was over budget {BUDGET_ALWAYS_BLOWN_CYCLES} cycles in a row",
            evidence=f"Over its target in each of the last {BUDGET_ALWAYS_BLOWN_CYCLES} complete cycles.",
            suggestion="Either the target is unrealistic or it is a habit: decide which.",
        )
        for name in inputs.always_over
    ]


def tips(inputs: HealthInputs, critical_codes: set[str]) -> list[HealthTip]:
    """Opportunities, in the advisor's order: a tip that breaks the order (prepaying with no buffer) is not offered."""
    found: list[HealthTip] = []
    buffer_full = inputs.buffer_target is not None and inputs.buffer_balance >= inputs.buffer_target
    blocked = bool(critical_codes & {"no_emergency_fund", "spending_exceeds_income"})
    if buffer_full and not blocked:
        for loan in sorted(inputs.loans, key=lambda x: x.rate, reverse=True):
            if loan.rate < PREPAY_MIN_RATE or loan.extra_monthly is None or loan.interest_saved is None:
                continue
            fee = "the early-repayment fee is unknown" if loan.fee_percent is None else f"the early-repayment fee is {loan.fee_percent}%"
            found.append(HealthTip(
                code="prepay_debt", title=f"Prepay '{loan.name}' ({loan.rate}% a year)", loan_id=loan.id,
                evidence=f"Balance {_eur(loan.balance)} at {loan.rate}%; {_eur(loan.extra_monthly)} extra each month saves "
                         f"{loan.months_saved} month(s) and {_eur(loan.interest_saved)} of interest ({fee}).",
                suggestion="Compare with what the same money could earn after tax; near the threshold show both.",
                estimated_gain=money(loan.interest_saved),
                gain_note="interest saved over the loan's life, before any early-repayment fee",
            ))
    if inputs.idle_cash > 0 and inputs.buffer_target is not None and inputs.buffer_balance < inputs.buffer_target:
        moved = min(inputs.idle_cash, inputs.buffer_target - inputs.buffer_balance)
        found.append(HealthTip(
            code="move_idle_cash", title="Idle cash in checking could fill the buffer",
            evidence=f"Checking holds {_eur(inputs.idle_cash)} above {IDLE_CASH_MONTHS} months of expenses while the buffer is short.",
            suggestion=f"Move up to {_eur(moved)} to the emergency fund account.", estimated_gain=money(moved),
            gain_note="amount that would go into the buffer",
        ))
    for name, movable in inputs.under_budget:
        found.append(HealthTip(
            code="budget_reset", title=f"'{name}' is under budget {BUDGET_ALWAYS_BLOWN_CYCLES} cycles in a row",
            evidence=f"Spend stayed below {int(BUDGET_RESET_USED_SHARE * 100)}% of its target in each of the last cycles.",
            suggestion=f"Lower the target and move about {_eur(movable)} a month to a goal.", estimated_gain=money(movable * 12),
            gain_note="per year, if moved to a goal every month", category=name,
        ))
    return found
