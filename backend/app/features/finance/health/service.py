import logging
import math
import statistics
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.accounts.repository import AccountRepository
from app.features.finance.accounts.schemas import AccountFilters
from app.features.finance.budgets.service import BudgetTargetService
from app.features.finance.goals.schemas import GoalProgress
from app.features.finance.goals.service import GoalService
from app.features.finance.health import scoring
from app.features.finance.health.repository import HealthSnapshotRepository
from app.features.finance.health.schemas import (
    HealthMetrics,
    HealthResponse,
    HealthSnapshotCreate,
    HealthSnapshotRead,
)
from app.features.finance.loans.service import LoanService
from app.features.finance.planning.repository import CURRENCY
from app.features.finance.planning.service import PlanningService, parse_account_ids
from app.features.finance.settings.service import FinanceSettingsService
from app.features.finance.transactions.schemas import NetWorthFilters
from app.features.finance.transactions.service import TransactionService
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

D = Decimal
_MONTHS = 12
_RECENT = 6
_BUDGET_CYCLES = 3
_IRREGULAR_INCOME = D("0.30")


def _months_until(today: date, target: date) -> int:
    return max(1, math.ceil((target - today).days / 30.44))


def _growth(latest: list[Decimal], before: list[Decimal]) -> Decimal | None:
    if len(latest) < _RECENT or len(before) < _RECENT or sum(before) <= 0:
        return None
    return ((sum(latest) / sum(before) - 1) * 100).quantize(D("0.1"))


class HealthService:
    """The checkup: composes cash flow, the emergency fund, goals, loans, budgets and net worth into a score, warnings
    and tips. All rules are in `scoring.py`; this class only gathers the inputs."""

    def __init__(self, session: AsyncSession, transactions: TransactionService, budgets: BudgetTargetService) -> None:
        self._planning = PlanningService(session)
        self._goals = GoalService(session)
        self._loans = LoanService(session)
        self._accounts = AccountRepository(session)
        self._settings = FinanceSettingsService(session)
        self._repo = HealthSnapshotRepository(session)
        self._transactions = transactions
        self._budgets = budgets

    async def checkup(self) -> HealthResponse:
        today = local_today()
        flow = await self._planning.cash_flow(_MONTHS)
        fund = await self._planning.emergency_fund()
        settings = await self._settings.get()
        notes: list[str] = []

        months = [m for m in flow.months if m.expenses > 0 or m.income > 0]
        recent = months[-_RECENT:]
        incomes = [m.income for m in recent if m.income > 0]
        income, source = await self._income_baseline(flow.planning_net_income, incomes)
        surpluses = [m.surplus for m in recent]
        total_income = sum((m.income for m in recent), D(0))
        savings_rate = (sum(surpluses, D(0)) / total_income) if total_income > 0 and len(recent) >= 3 else None

        fixed, debt = self._fixed_and_debt(flow)
        budgets_total, within, always_over, under = await self._budget_facts()
        change_6m, change_12m, net_worth = await self._net_worth_facts(today)
        goals = [self._goal_facts(g, today) for g in await self._goals.list("active")]
        loans = await self._loan_facts(max(statistics.median(surpluses), D(0)) if surpluses else D(0))
        missing = await self._missing_months(today)

        inputs = scoring.HealthInputs(
            income=income,
            typical_expenses=flow.typical_monthly_expenses,
            surplus_recent=surpluses[-3:],
            surplus_median=D(str(statistics.median(surpluses))) if surpluses else None,
            savings_rate=savings_rate,
            fixed_costs=fixed,
            debt_payments=debt,
            buffer_balance=fund.balance,
            buffer_target=fund.target,
            buffer_months=fund.months_covered,
            budgets_total=budgets_total,
            budgets_within=within,
            always_over=always_over,
            under_budget=under,
            net_worth_change_6m=change_6m,
            net_worth_change_12m=change_12m,
            income_growth_points=_growth([m.income for m in months[-_RECENT:]], [m.income for m in months[-2 * _RECENT:-_RECENT]]),
            spend_growth_points=_growth([m.expenses for m in months[-_RECENT:]], [m.expenses for m in months[-2 * _RECENT:-_RECENT]]),
            goals=goals,
            loans=loans,
            idle_cash=await self._idle_cash(flow.typical_monthly_expenses),
            missing_months=missing,
            months_with_data=len([m for m in months if m.expenses > 0]),
        )
        total, components = scoring.score(inputs)
        found_warnings = scoring.warnings(inputs)
        found_tips = scoring.tips(inputs, {w.code for w in found_warnings if w.severity == "critical"})

        confidence = "low" if flow.confidence == "low" or missing >= 2 or income is None else "ok"
        if source == "planning_net_income":
            notes.append("Ratios use the planning net income setting, not the observed income.")
        if source == "lower_quartile":
            notes.append("Income is irregular: ratios use the lower quartile of the last months, not the median.")
        if income is None:
            notes.append("No income found: set planning_net_income or import income transactions.")
        if settings.planning_excluded_account_ids:
            notes.append("Ignored accounts (planning setting) are left out of every figure.")
        notes.extend(flow.notes + fund.notes)

        metrics = HealthMetrics(
            income_monthly=income, income_source=source, expenses_typical=flow.typical_monthly_expenses,
            savings_rate=scoring.money(savings_rate) if savings_rate is not None else None,
            fixed_costs_monthly=scoring.money(fixed), debt_payments_monthly=scoring.money(debt),
            fixed_cost_share=scoring.fixed_cost_share(inputs), debt_share=scoring.debt_share(inputs),
            emergency_fund_months=fund.months_covered, emergency_fund_balance=fund.balance,
            emergency_fund_target=fund.target, net_worth=net_worth, net_worth_change_6m=change_6m,
            net_worth_change_12m=change_12m, months_with_data=inputs.months_with_data, missing_months=missing,
        )
        period_from = date.fromisoformat(f"{months[0].period}-01") if months else today
        return HealthResponse(
            period_from=period_from, period_to=today, score=total, confidence=confidence, components=components,
            metrics=metrics, warnings=found_warnings, tips=found_tips, notes=list(dict.fromkeys(notes)),
        )

    async def snapshot(self, data: HealthSnapshotCreate) -> HealthSnapshotRead:
        result = await self.checkup()
        row = await self._repo.create(
            period_from=result.period_from, period_to=result.period_to, score=result.score, confidence=result.confidence,
            components=[c.model_dump(mode="json") for c in result.components],
            metrics=result.metrics.model_dump(mode="json"),
            warnings=[w.model_dump(mode="json") for w in result.warnings],
            tips=[t.model_dump(mode="json") for t in result.tips], notes=data.notes,
        )
        logger.info("Health snapshot stored: id=%d score=%s warnings=%d", row.id, row.score, len(result.warnings))
        return HealthSnapshotRead.model_validate(row)

    async def history(self, limit: int) -> list[HealthSnapshotRead]:
        return [HealthSnapshotRead.model_validate(r) for r in await self._repo.list(limit)]

    async def _income_baseline(self, net_income: Decimal | None, incomes: list[Decimal]):
        """The conservative net income when set; else the median of recent months, or the lower quartile when the
        months differ by more than 30% (irregular income plans on the low end)."""
        if net_income is not None:
            return net_income, "planning_net_income"
        if not incomes:
            return None, "unknown"
        median = D(str(statistics.median(incomes)))
        if len(incomes) >= 4 and median > 0 and (max(incomes) - min(incomes)) / median > _IRREGULAR_INCOME:
            quartile = D(str(statistics.quantiles(incomes, n=4)[0]))
            return scoring.money(quartile), "lower_quartile"
        return scoring.money(median), "median"

    @staticmethod
    def _fixed_and_debt(flow) -> tuple[Decimal, Decimal]:
        """Next month's committed outgoings: fixed = recurring + installments + loans; debt = installments + loans."""
        if not flow.upcoming_committed:
            return D(0), D(0)
        first = flow.upcoming_committed[0]
        return first.total, first.installments + first.loans

    async def _budget_facts(self) -> tuple[int, int, list[str], list[tuple[str, Decimal]]]:
        """Budget adherence over the last complete cycles (the current one is still filling up)."""
        history = (await self._budgets.get_history(_BUDGET_CYCLES + 1))[1:]
        within = total = 0
        by_category: dict[str, list[tuple[Decimal, Decimal]]] = {}
        for cycle in history:
            for item in cycle.items:
                if not item.limit_amount or item.limit_amount <= 0:
                    continue
                total += 1
                within += 1 if item.spent <= item.limit_amount else 0
                by_category.setdefault(item.category_name, []).append((item.limit_amount, item.spent))
        always_over, under = [], []
        for name, rows in by_category.items():
            if len(rows) < _BUDGET_CYCLES:
                continue
            if all(spent > limit for limit, spent in rows):
                always_over.append(name)
            elif all(spent < limit * scoring.BUDGET_RESET_USED_SHARE for limit, spent in rows):
                under.append((name, scoring.money(max(rows[0][0] - max(spent for _, spent in rows), D(0)))))
        return total, within, sorted(always_over), sorted(under)

    async def _net_worth_facts(self, today: date):
        start = date(today.year - 1, today.month, 1)
        series = (await self._transactions.net_worth_history(NetWorthFilters(from_date=start, to_date=today, currency=CURRENCY), "month")).items
        if len(series) < 2:
            return None, None, series[-1].total if series else None
        latest = series[-1].total
        six = series[-(_RECENT + 1)] if len(series) > _RECENT else series[0]
        return latest - six.total, latest - series[0].total if len(series) > _RECENT * 2 - 1 else None, latest

    @staticmethod
    def _goal_facts(goal: GoalProgress, today: date) -> scoring.GoalFacts:
        needed = None
        if goal.kind == "save" and goal.target_date and goal.gap and goal.gap > 0 and goal.target_date > today:
            needed = scoring.money(goal.gap / _months_until(today, goal.target_date))
        return scoring.GoalFacts(
            id=goal.id, name=goal.name, kind=goal.kind, gap=goal.gap,
            plan_monthly=goal.plan.monthly_contribution if goal.plan else None, needed_monthly=needed, on_track=goal.on_track,
        )

    async def _loan_facts(self, surplus: Decimal) -> list[scoring.LoanFacts]:
        facts = []
        extra = (surplus // 10) * 10
        for loan in await self._loans.list("active"):
            fact = scoring.LoanFacts(
                id=loan.id, name=loan.name, rate=loan.annual_rate, balance=loan.computed_balance_left,
                fee_percent=loan.early_repayment_fee_percent,
            )
            if extra > 0 and not loan.never_paid_off and loan.computed_balance_left > 0:
                what = await self._loans.what_if(loan.id, extra, D(0))
                if what is not None:
                    fact.extra_monthly, fact.interest_saved, fact.months_saved = extra, what.interest_saved, what.months_saved
            facts.append(fact)
        return facts

    async def _missing_months(self, today: date) -> int:
        """Complete months of the last 6 with no imported transaction at all."""
        first = date(today.year, today.month, 1)
        start = date(first.year - 1, first.month + 6, 1) if first.month <= 6 else date(first.year, first.month - 6, 1)
        coverage = await self._transactions.transaction_coverage(None, "month", start, today)
        have = {i.period for i in coverage.items if i.count > 0}
        expected = []
        y, m = start.year, start.month
        while date(y, m, 1) < first:
            expected.append(f"{y:04d}-{m:02d}")
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return len([p for p in expected if p not in have])

    async def _idle_cash(self, typical: Decimal | None) -> Decimal:
        """Checking balance above two months of expenses (the planning-ignored accounts left out)."""
        if not typical:
            return D(0)
        settings = await self._settings.get()
        excluded = set(parse_account_ids(settings.planning_excluded_account_ids))
        accounts = await self._accounts.list(AccountFilters(is_active=True, currency=CURRENCY))
        checking = sum((a.balance for a in accounts if a.type == "checking" and a.id not in excluded), D(0))
        return max(scoring.money(checking - typical * scoring.IDLE_CASH_MONTHS), D(0))
