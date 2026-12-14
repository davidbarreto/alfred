import logging
import statistics
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.accounts.repository import AccountRepository
from app.features.finance.accounts.schemas import AccountFilters
from app.features.finance.installment_plans.service import InstallmentPlanService
from app.features.finance.loans.amortization import add_months
from app.features.finance.loans.service import LoanService
from app.features.finance.planning.repository import CURRENCY, PlanningRepository
from app.features.finance.planning.schemas import (
    CashFlowResponse,
    EmergencyFundResponse,
    EmergencyStage,
    MonthFlow,
    UpcomingMonth,
)
from app.features.finance.recurring_transactions.repository import RecurringTransactionRepository
from app.features.finance.recurring_transactions.tables import RecurringTransaction
from app.features.finance.settings.service import FinanceSettingsService
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")
_LOW_CONFIDENCE_MONTHS = 3
_HISTORY_MONTHS = 12
_UPCOMING_MONTHS = 6
_FIXED_STAGES = (1, 3)
_PER_MONTH = {"MONTHLY": Decimal(1), "WEEKLY": Decimal(52) / 12, "DAILY": Decimal(365) / 12, "YEARLY": Decimal(1) / 12}


def _money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def parse_account_ids(raw: str) -> list[int]:
    """A comma-separated list of account ids from a setting; anything that is not a number is skipped."""
    return [int(part) for part in raw.replace(" ", "").split(",") if part.isdigit()]


def monthly_equivalent(rule: str, amount: Decimal) -> Decimal:
    """What a recurring rule costs per month on average (a yearly rule is a twelfth, a weekly one 52/12 times)."""
    parts = dict(p.split("=", 1) for p in rule.upper().split(";") if "=" in p)
    freq = parts.get("FREQ", "MONTHLY").split(":")[-1]
    try:
        interval = max(int(parts.get("INTERVAL", "1")), 1)
    except ValueError:
        interval = 1
    return _money(amount * _PER_MONTH.get(freq, Decimal(1)) / interval)


_IRREGULAR_INCOME = Decimal("0.30")


def income_baseline(net_income: Decimal | None, incomes: list[Decimal]) -> tuple[Decimal | None, str]:
    """The conservative net income when set; else the median of recent months, or their lower quartile when the months
    differ by more than 30% (irregular income plans on the low end). Returns the amount and where it came from."""
    if net_income is not None:
        return net_income, "planning_net_income"
    if not incomes:
        return None, "unknown"
    median = Decimal(str(statistics.median(incomes)))
    if len(incomes) >= 4 and median > 0 and (max(incomes) - min(incomes)) / median > _IRREGULAR_INCOME:
        return _money(Decimal(str(statistics.quantiles(incomes, n=4)[0]))), "lower_quartile"
    return _money(median), "median"


def _first_of_month(day: date) -> date:
    return day.replace(day=1)


def _shift_month(day: date, months: int) -> date:
    return add_months(_first_of_month(day), months)


class PlanningService:
    """The numbers the financial advisor hangs its plan on: cash flow and the emergency fund."""

    def __init__(self, session: AsyncSession) -> None:
        self._repo = PlanningRepository(session)
        self._accounts = AccountRepository(session)
        self._recurring = RecurringTransactionRepository(session)
        self._settings = FinanceSettingsService(session)
        self._loans = LoanService(session)
        self._installments = InstallmentPlanService(session)

    async def excluded_account_ids(self) -> list[int]:
        return parse_account_ids((await self._settings.get()).planning_excluded_account_ids)

    async def _committed_links(self) -> tuple[list[str], list[int], list[str], set[int]]:
        """Merchants of active recurring expense rules, plus the loans' payment links: (merchants, category ids,
        merchant patterns, recurring ids that belong to a loan)."""
        rules = [
            r for r in await self._recurring.list_active()
            if r.type == "expense" and r.currency == CURRENCY
        ]
        loans = await self._loans.list("active")
        loan_rule_ids = {loan.payment_recurring_id for loan in loans if loan.payment_recurring_id}
        merchants = sorted({r.merchant.lower() for r in rules if r.merchant})
        categories = sorted({loan.payment_category_id for loan in loans if loan.payment_category_id})
        patterns = sorted({loan.payment_merchant_pattern.lower() for loan in loans if loan.payment_merchant_pattern})
        return merchants, categories, patterns, loan_rule_ids

    async def _monthly_rows(self, months: int, today: date) -> list[tuple[str, Decimal, Decimal, Decimal]]:
        """Complete months only (the current one is still filling up), oldest first."""
        end = _first_of_month(today) - timedelta(days=1)
        start = _shift_month(today, -months)
        merchants, categories, patterns, _ = await self._committed_links()
        return await self._repo.monthly_flow(start, end, await self.excluded_account_ids(), merchants, categories, patterns)

    async def typical_monthly_expenses(self, today: date | None = None) -> tuple[Decimal | None, int]:
        """Median of the last 12 complete monthly expense totals, and how many months it rests on."""
        rows = await self._monthly_rows(_HISTORY_MONTHS, today or local_today())
        totals = [expenses for _, _, expenses, _ in rows if expenses > 0]
        if not totals:
            return None, 0
        return _money(Decimal(statistics.median(totals))), len(totals)

    async def cash_flow(self, months: int = 6) -> CashFlowResponse:
        today = local_today()
        rows = await self._monthly_rows(max(months, _HISTORY_MONTHS), today)
        shown = rows[-months:]
        items = [
            MonthFlow(
                period=period, income=_money(income), expenses=_money(expenses), committed=_money(committed),
                variable=_money(expenses - committed), surplus=_money(income - expenses),
            )
            for period, income, expenses, committed in shown
        ]
        totals = [expenses for _, _, expenses, _ in rows if expenses > 0]
        typical = _money(Decimal(statistics.median(totals))) if totals else None
        incomes = [income for _, income, _, _ in shown if income > 0]
        settings = await self._settings.get()
        upcoming, without_amount = await self._upcoming_committed(today)
        notes: list[str] = []
        if len(totals) < _LOW_CONFIDENCE_MONTHS:
            notes.append(f"Only {len(totals)} month(s) of expenses: typical expenses are a weak estimate.")
        if without_amount:
            notes.append(f"{without_amount} open installment plan(s) have no known amount and are left out of the upcoming total.")
        if settings.planning_net_income is None:
            notes.append("planning_net_income is not set: plan on the income shown only after the user confirms a base.")
        return CashFlowResponse(
            currency=CURRENCY,
            months=items,
            typical_monthly_expenses=typical,
            average_income=_money(Decimal(sum(incomes)) / len(incomes)) if incomes else None,
            planning_net_income=Decimal(str(settings.planning_net_income)) if settings.planning_net_income is not None else None,
            upcoming_committed=upcoming,
            installment_plans_without_amount=without_amount,
            excluded_account_ids=await self.excluded_account_ids(),
            confidence="low" if len(totals) < _LOW_CONFIDENCE_MONTHS else "ok",
            notes=notes,
        )

    async def committed_series(self, months: int) -> list[UpcomingMonth]:
        """The committed outgoings of each of the next `months` months (installments end, loans end with their schedule)."""
        series, _ = await self._upcoming_committed(local_today(), months)
        return series

    async def _upcoming_committed(self, today: date, count: int = _UPCOMING_MONTHS) -> tuple[list[UpcomingMonth], int]:
        """The next months' committed outgoings: installment plans (an even split of the original amount), active
        loans' payments and active recurring expense rules (loan payments not counted twice)."""
        excluded = set(await self.excluded_account_ids())
        periods = [_shift_month(today, k) for k in range(1, count + 1)]
        installments = {p: Decimal("0") for p in periods}
        loans = {p: Decimal("0") for p in periods}
        without_amount = 0
        for plan in await self._installments.list(status="open"):
            if plan.account_id in excluded:
                continue
            remaining = max(plan.total_installments - plan.captured_installments, 0)
            if plan.original_amount is None or not plan.total_installments:
                without_amount += 1
                continue
            each = plan.original_amount / plan.total_installments
            for period in periods[:remaining]:
                installments[period] += each
        for loan in await self._loans.list("active"):
            for k, period in enumerate(periods):
                # A loan whose payment never covers the interest has no end: it keeps costing the payment.
                if loan.payments_remaining is None or loan.payments_remaining > k:
                    loans[period] += loan.monthly_payment
        _, _, _, loan_rule_ids = await self._committed_links()
        recurring_total = Decimal("0")
        rules: list[RecurringTransaction] = await self._recurring.list_active()
        for rule in rules:
            if rule.type != "expense" or rule.currency != CURRENCY or rule.id in loan_rule_ids or rule.account_id in excluded:
                continue
            recurring_total += monthly_equivalent(rule.recurrence_rule, rule.amount)
        upcoming = [
            UpcomingMonth(
                period=p.strftime("%Y-%m"), installments=_money(installments[p]), loans=_money(loans[p]),
                recurring=_money(recurring_total), total=_money(installments[p] + loans[p] + recurring_total),
            )
            for p in periods
        ]
        return upcoming, without_amount

    async def emergency_fund_accounts(self) -> list[int]:
        """The configured accounts, else every active savings or cash account; the ignored ones never count."""
        settings = await self._settings.get()
        excluded = set(parse_account_ids(settings.planning_excluded_account_ids))
        configured = parse_account_ids(settings.emergency_fund_account_ids)
        if configured:
            return [a for a in configured if a not in excluded]
        accounts = await self._accounts.list(AccountFilters(is_active=True, currency=CURRENCY))
        return [a.id for a in accounts if a.type in ("savings", "cash") and a.id not in excluded]

    async def emergency_fund_balance(self) -> tuple[Decimal, list[int]]:
        ids = await self.emergency_fund_accounts()
        accounts = await self._accounts.list(AccountFilters(currency=CURRENCY))
        return sum((a.balance for a in accounts if a.id in ids), Decimal("0")), ids

    async def emergency_fund(self) -> EmergencyFundResponse:
        settings = await self._settings.get()
        balance, account_ids = await self.emergency_fund_balance()
        typical, history = await self.typical_monthly_expenses()
        notes: list[str] = []
        fixed = Decimal(str(settings.emergency_fund_target)) if settings.emergency_fund_target is not None else None
        if fixed is not None:
            target, source = fixed, "fixed"
        elif typical is not None:
            target, source = _money(typical * settings.emergency_fund_months), "months"
        else:
            target, source = None, "unknown"
            notes.append("No expense history yet: set emergency_fund_target or import more months.")
        if not account_ids:
            notes.append("No account counts as the emergency fund: set emergency_fund_account_ids.")
        if history < _LOW_CONFIDENCE_MONTHS:
            notes.append(f"Only {history} month(s) of expenses: the target is a weak estimate.")

        stages: list[EmergencyStage] = []
        next_months: int | None = None
        next_amount: Decimal | None = None
        if typical is not None:
            final = settings.emergency_fund_months
            stage_months = sorted({m for m in (*_FIXED_STAGES, final) if m <= final})
            for m in stage_months:
                amount = _money(typical * m)
                stages.append(EmergencyStage(months=m, amount=amount, reached=balance >= amount))
            upcoming = next((s for s in stages if not s.reached), None)
            if upcoming is not None:
                next_months, next_amount = upcoming.months, upcoming.amount
        covered = _money(balance / typical) if typical else None
        return EmergencyFundResponse(
            currency=CURRENCY,
            account_ids=account_ids,
            balance=_money(balance),
            typical_monthly_expenses=typical,
            months_of_history=history,
            target=target,
            target_source=source,
            months_covered=covered,
            gap=_money(max(target - balance, Decimal("0"))) if target is not None else None,
            stages=stages,
            next_stage_months=next_months,
            next_stage_amount=next_amount,
            confidence="low" if history < _LOW_CONFIDENCE_MONTHS else "ok",
            notes=notes,
        )

    @staticmethod
    def months_to_reach(gap: Decimal, monthly: Decimal) -> int | None:
        if gap <= 0:
            return 0
        if monthly <= 0:
            return None
        return int((gap / monthly).to_integral_value(rounding=ROUND_CEILING))
