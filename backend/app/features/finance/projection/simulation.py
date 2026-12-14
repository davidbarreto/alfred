"""Month-by-month projection of the buffer, loans and goals: a pure function of `SimInputs` and a `Scenario`.

One month per step, up to ten years, nominal money. Prices and income compound yearly rates monthly. The surplus of each
month is allocated by the plan (each goal's planned contribution, in priority order) or, when the scenario ignores the
plans, down the advisor's ladder (buffer to one month, buffer to target, loans at 4% or more by rate, then savings
goals by priority). A deficit is drawn from the buffer. Nothing here touches the database.
"""
from dataclasses import dataclass, field
from decimal import Decimal

D = Decimal
HORIZON_MONTHS = 120
LADDER_MIN_RATE = D("4")


@dataclass
class SimGoal:
    id: int
    name: str
    kind: str  # buffer | save | pay_off
    priority: int
    current: Decimal
    target: Decimal | None
    plan_monthly: Decimal | None
    loan_id: int | None = None


@dataclass
class SimLoan:
    id: int
    name: str
    balance: Decimal
    annual_rate: Decimal
    payment: Decimal


@dataclass
class Scenario:
    name: str
    income: Decimal
    variable: Decimal
    inflation_pct: Decimal
    income_growth_pct: Decimal
    use_plans: bool


@dataclass
class SimInputs:
    buffer: Decimal
    typical_expenses: Decimal
    buffer_months: int
    buffer_fixed_target: Decimal | None
    recurring: list[Decimal]  # per month, today's prices
    installments: list[Decimal]
    goals: list[SimGoal] = field(default_factory=list)
    loans: list[SimLoan] = field(default_factory=list)
    extra_monthly: Decimal = D(0)
    one_offs: list[tuple[int, Decimal]] = field(default_factory=list)  # (month index from 1, amount spent)
    prepay: tuple[int, Decimal] | None = None  # (loan id, lump now)


@dataclass
class SimResult:
    scenario: str
    reached: dict[str, int | None]  # milestone code -> first month index (0 = already), None = not within the horizon
    series: list[tuple[int, Decimal, Decimal]]  # (month, buffer, loans total)


def _grow(rate_pct: Decimal, month: int) -> Decimal:
    return (D(1) + rate_pct / 100) ** (D(month) / 12)


def milestone_codes(inputs: SimInputs) -> list[str]:
    codes = ["buffer_1", "buffer_target"]
    codes += [f"loan:{loan.id}" for loan in inputs.loans]
    if inputs.loans:
        codes.append("debt_free")
    codes += [f"goal:{g.id}" for g in inputs.goals if g.kind == "save" and g.target]
    return codes


def run(inputs: SimInputs, scenario: Scenario, months: int = HORIZON_MONTHS) -> SimResult:
    buffer = inputs.buffer
    balances = {loan.id: loan.balance for loan in inputs.loans}
    rates = {loan.id: loan.annual_rate for loan in inputs.loans}
    payments = {loan.id: loan.payment for loan in inputs.loans}
    saved = {g.id: g.current for g in inputs.goals if g.kind == "save"}
    one_offs: dict[int, Decimal] = {}
    for month, amount in inputs.one_offs:
        one_offs[month] = one_offs.get(month, D(0)) + amount
    if inputs.prepay is not None:
        loan_id, amount = inputs.prepay
        if loan_id in balances:
            balances[loan_id] = max(balances[loan_id] - amount, D(0))
            one_offs[1] = one_offs.get(1, D(0)) + amount

    reached: dict[str, int | None] = {code: None for code in milestone_codes(inputs)}
    series: list[tuple[int, Decimal, Decimal]] = []

    def check(month: int, expenses: Decimal) -> None:
        if reached["buffer_1"] is None and buffer >= expenses:
            reached["buffer_1"] = month
        target = inputs.buffer_fixed_target if inputs.buffer_fixed_target is not None else expenses * inputs.buffer_months
        if reached["buffer_target"] is None and target > 0 and buffer >= target:
            reached["buffer_target"] = month
        for loan in inputs.loans:
            if reached[f"loan:{loan.id}"] is None and balances[loan.id] <= 0:
                reached[f"loan:{loan.id}"] = month
        if "debt_free" in reached and reached["debt_free"] is None and all(b <= 0 for b in balances.values()):
            reached["debt_free"] = month
        for goal in inputs.goals:
            code = f"goal:{goal.id}"
            if code in reached and reached[code] is None and goal.target and saved[goal.id] >= goal.target:
                reached[code] = month

    check(0, inputs.typical_expenses)
    for month in range(1, months + 1):
        expenses = inputs.typical_expenses * _grow(scenario.inflation_pct, month)
        income = scenario.income * _grow(scenario.income_growth_pct, month)
        variable = scenario.variable * _grow(scenario.inflation_pct, month)
        recurring = (inputs.recurring[month - 1] if month <= len(inputs.recurring) else inputs.recurring[-1] if inputs.recurring else D(0))
        recurring *= _grow(scenario.inflation_pct, month)
        installments = inputs.installments[month - 1] if month <= len(inputs.installments) else D(0)

        loan_payments = D(0)
        for loan_id in balances:
            if balances[loan_id] <= 0:
                continue
            interest = balances[loan_id] * rates[loan_id] / 100 / 12
            paid = min(payments[loan_id], balances[loan_id] + interest)
            balances[loan_id] = balances[loan_id] + interest - paid
            loan_payments += paid

        surplus = income - variable - recurring - installments - loan_payments + inputs.extra_monthly - one_offs.get(month, D(0))
        if surplus < 0:
            buffer += surplus
        else:
            buffer, surplus = _allocate(inputs, scenario, month, expenses, surplus, buffer, balances, rates, saved)
        check(month, expenses)
        series.append((month, buffer, sum(balances.values(), D(0))))
    return SimResult(scenario=scenario.name, reached=reached, series=series)


def _buffer_target(inputs: SimInputs, expenses: Decimal) -> Decimal:
    return inputs.buffer_fixed_target if inputs.buffer_fixed_target is not None else expenses * inputs.buffer_months


def _allocate(inputs, scenario, month, expenses, surplus, buffer, balances, rates, saved):
    goals = sorted(inputs.goals, key=lambda g: (g.kind != "buffer", g.priority, g.id))
    if scenario.use_plans:
        for goal in goals:
            amount = min(goal.plan_monthly or D(0), surplus)
            if amount <= 0:
                continue
            if goal.kind == "buffer":
                buffer += amount
            elif goal.kind == "save":
                saved[goal.id] += amount
            elif goal.loan_id in balances and balances[goal.loan_id] > 0:
                amount = min(amount, balances[goal.loan_id])
                balances[goal.loan_id] -= amount
            else:
                amount = D(0)
            surplus -= amount
        return buffer, surplus

    # The ladder: buffer to one month, buffer to target, loans at 4% or more (highest rate first), savings goals.
    def to_buffer(limit: Decimal) -> None:
        nonlocal buffer, surplus
        room = max(limit - buffer, D(0))
        put = min(room, surplus)
        buffer += put
        surplus -= put

    to_buffer(expenses)
    to_buffer(_buffer_target(inputs, expenses))
    for loan_id in sorted(balances, key=lambda i: rates[i], reverse=True):
        if rates[loan_id] >= LADDER_MIN_RATE and balances[loan_id] > 0 and surplus > 0:
            put = min(balances[loan_id], surplus)
            balances[loan_id] -= put
            surplus -= put
    for goal in goals:
        if goal.kind == "save" and goal.target and surplus > 0:
            put = min(max(goal.target - saved[goal.id], D(0)), surplus)
            saved[goal.id] += put
            surplus -= put
    return buffer, surplus
