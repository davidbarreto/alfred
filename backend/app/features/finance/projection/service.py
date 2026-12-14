import logging
import math
import statistics
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.goals.schemas import GoalProgress
from app.features.finance.goals.service import GoalService
from app.features.finance.loans.amortization import add_months
from app.features.finance.loans.service import LoanService
from app.features.finance.planning.service import PlanningService, income_baseline
from app.features.finance.projection import simulation
from app.features.finance.projection.schemas import ProjectionMilestone, ProjectionPoint, ProjectionResponse
from app.features.finance.settings.service import FinanceSettingsService
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

D = Decimal
_RECENT = 6
_CAUTIOUS_INFLATION_EXTRA = D("1.5")
_MIN_MONTHS = 3
_MAX_SERIES_MONTHS = 120


def _quartile(values: list[Decimal], which: int) -> Decimal:
    """Lower (0) or upper (2) quartile; with fewer than 4 values the minimum or the maximum."""
    if len(values) < 4:
        return min(values) if which == 0 else max(values)
    return D(str(statistics.quantiles(values, n=4)[which]))


def _month_label(today: date, index: int | None) -> str | None:
    if index is None:
        return None
    return add_months(today.replace(day=1), index).strftime("%Y-%m")


class ProjectionService:
    """"When will I get there?": runs the simulation for the plan, current and cautious scenarios and reports the month
    each milestone is reached. The skill explains the dates; it never extrapolates by itself."""

    def __init__(self, session: AsyncSession) -> None:
        self._planning = PlanningService(session)
        self._goals = GoalService(session)
        self._loans = LoanService(session)
        self._settings = FinanceSettingsService(session)

    async def project(
        self,
        extra_monthly: Decimal = D(0),
        one_off_amount: Decimal = D(0),
        one_off_in_months: int = 1,
        prepay_loan_id: int | None = None,
        prepay_amount: Decimal = D(0),
        months: int = simulation.HORIZON_MONTHS,
        with_series: bool = False,
    ) -> ProjectionResponse:
        today = local_today()
        flow = await self._planning.cash_flow(12)
        fund = await self._planning.emergency_fund()
        settings = await self._settings.get()
        notes: list[str] = []

        history = [m for m in flow.months if m.income > 0 or m.expenses > 0][-_RECENT:]
        incomes = [m.income for m in history if m.income > 0]
        variables = [m.variable for m in history if m.variable > 0]
        income, source = income_baseline(flow.planning_net_income, incomes)
        if income is None or not variables or fund.typical_monthly_expenses is None:
            return ProjectionResponse(
                as_of=today, horizon_months=months, assumptions={}, milestones=[],
                notes=["Not enough history to project: need income and spending from complete months. Import more statements first."],
            )
        if len(history) < _MIN_MONTHS:
            notes.append(f"Only {len(history)} complete month(s) of data: treat every date as a rough guess.")
        if source != "median":
            notes.append(f"Income is the {source.replace('_', ' ')} figure, not a plain average.")
        variable = D(str(statistics.median(variables)))

        series = await self._planning.committed_series(months)
        recurring, installments = [s.recurring for s in series], [s.installments for s in series]
        goals = await self._goals.list("active")
        loans = [loan for loan in await self._loans.list("active") if not loan.never_paid_off]
        for loan in await self._loans.list("active"):
            if loan.never_paid_off:
                notes.append(f"Loan '{loan.name}' payment does not cover its interest: it is left out of the projection.")
        inputs = simulation.SimInputs(
            buffer=fund.balance, typical_expenses=fund.typical_monthly_expenses, buffer_months=settings.emergency_fund_months,
            buffer_fixed_target=D(str(settings.emergency_fund_target)) if settings.emergency_fund_target is not None else None,
            recurring=recurring, installments=installments,
            goals=[self._sim_goal(g, loans) for g in goals if self._usable(g, loans)],
            loans=[simulation.SimLoan(l.id, l.name, l.computed_balance_left, l.annual_rate, l.monthly_payment) for l in loans],
            extra_monthly=extra_monthly,
            one_offs=[(one_off_in_months, one_off_amount)] if one_off_amount else [],
            prepay=(prepay_loan_id, prepay_amount) if prepay_loan_id and prepay_amount > 0 else None,
        )
        inflation, growth = D(str(settings.inflation_rate)), D(str(settings.income_growth_rate))
        scenarios = {
            "plan": simulation.Scenario("plan", income, variable, inflation, growth, use_plans=True),
            "current": simulation.Scenario("current", income, variable, inflation, growth, use_plans=False),
            "cautious": simulation.Scenario(
                "cautious", min(income, _quartile(incomes, 0)), max(variable, _quartile(variables, 2)),
                inflation + _CAUTIOUS_INFLATION_EXTRA, growth, use_plans=True,
            ),
        }
        results = {name: simulation.run(inputs, scenario, months) for name, scenario in scenarios.items()}

        milestones = self._milestones(inputs, goals, results, today, fund.target)
        return ProjectionResponse(
            as_of=today, horizon_months=months,
            assumptions={
                "income_monthly": str(income), "income_source": source, "variable_spend_monthly": str(variable.quantize(D("0.01"))),
                "inflation_pct": str(inflation), "income_growth_pct": str(growth),
                "cautious": f"lower-quartile income, upper-quartile variable spend, inflation +{_CAUTIOUS_INFLATION_EXTRA} points",
                "plan": "each goal's planned monthly amount, in priority order", "current": "no plans: all surplus down the ladder",
                "what_if": {"extra_monthly": str(extra_monthly), "one_off": str(one_off_amount), "prepay": str(prepay_amount)},
                "left_out": "interest on savings and investment returns are not modelled",
            },
            milestones=milestones,
            series=[
                ProjectionPoint(month=_month_label(today, m) or "", buffer=b.quantize(D("0.01")), loans=l.quantize(D("0.01")))
                for m, b, l in results["plan"].series[:_MAX_SERIES_MONTHS]
            ] if with_series else [],
            notes=notes,
        )

    @staticmethod
    def _usable(goal: GoalProgress, loans) -> bool:
        return goal.kind != "pay_off" or any(l.id == goal.loan_id for l in loans)

    @staticmethod
    def _sim_goal(goal: GoalProgress, loans) -> simulation.SimGoal:
        return simulation.SimGoal(
            id=goal.id, name=goal.name, kind=goal.kind, priority=goal.priority, current=goal.current_amount, target=goal.target,
            plan_monthly=goal.plan.monthly_contribution if goal.plan else None, loan_id=goal.loan_id,
        )

    @staticmethod
    def _milestones(inputs, goals, results, today: date, buffer_target: Decimal | None) -> list[ProjectionMilestone]:
        by_goal = {g.id: g for g in goals}
        loan_names = {l.id: l.name for l in inputs.loans}
        out: list[ProjectionMilestone] = []
        for code in simulation.milestone_codes(inputs):
            kind, _, ident = code.partition(":")
            label, goal_id, loan_id, target_date, needed = code, None, None, None, None
            if code == "buffer_1":
                label = "Emergency fund: 1 month of expenses"
            elif code == "buffer_target":
                label = f"Emergency fund: {inputs.buffer_months} months of expenses" + (f" (target {buffer_target})" if buffer_target else "")
            elif kind == "loan":
                loan_id = int(ident)
                label = f"Loan paid off: {loan_names[loan_id]}"
            elif code == "debt_free":
                label = "Debt free (every loan paid off)"
            elif kind == "goal":
                goal_id = int(ident)
                goal = by_goal[goal_id]
                label, target_date = f"Goal reached: {goal.name}", goal.target_date
            months = {name: r.reached[code] for name, r in results.items()}
            note = None
            if target_date is not None and goal_id is not None:
                plan_idx = months["plan"]
                late = plan_idx is None or add_months(today.replace(day=1), plan_idx) > target_date
                if late and by_goal[goal_id].gap and by_goal[goal_id].gap > 0:
                    left = max(1, math.ceil((target_date - today).days / 30.44))
                    needed = (by_goal[goal_id].gap / left).quantize(D("0.01"))
                    note = "The plan misses the target date: this is the monthly amount that would reach it."
            out.append(ProjectionMilestone(
                code=code, label=label, goal_id=goal_id, loan_id=loan_id, target_date=target_date,
                already_reached=months["plan"] == 0 and months["current"] == 0,
                plan=_month_label(today, months["plan"]), current=_month_label(today, months["current"]),
                cautious=_month_label(today, months["cautious"]), needed_monthly=needed, note=note,
            ))
        return out
