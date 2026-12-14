"""Pure loan arithmetic: the payment schedule, the balance on a date and prepayment what-ifs.

Nothing here touches the database. Payment ``k`` falls due ``k`` months after the loan's start date (clamped to the
month's last day); interest accrues monthly at ``annual_rate / 12``. A loan that carries a lender-statement anchor
(``balance_left`` as of a date) is rolled forward from the anchor instead of from the principal, so the figures match
the statement.
"""
import calendar
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

_CENT = Decimal("0.01")
_MAX_PAYMENTS = 600


def _money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def add_months(start: date, months: int) -> date:
    index = start.year * 12 + (start.month - 1) + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(start.day, calendar.monthrange(year, month + 1)[1]))


@dataclass(frozen=True)
class Installment:
    due: date
    interest: Decimal
    principal: Decimal
    balance_after: Decimal

    @property
    def payment(self) -> Decimal:
        return self.interest + self.principal


def build_schedule(
    balance: Decimal, annual_rate: Decimal, payment: Decimal, first_due: date, day_anchor: date,
) -> list[Installment]:
    """Installments from ``balance`` until it is paid off. ``first_due`` is the first payment still to come and
    ``day_anchor`` the date whose day of month the payments keep. Empty when ``balance`` is not positive; stops at
    ``_MAX_PAYMENTS`` when the payment does not even cover the interest (the loan never ends)."""
    monthly_rate = annual_rate / Decimal(100) / Decimal(12)
    first_offset = (first_due.year - day_anchor.year) * 12 + first_due.month - day_anchor.month
    installments: list[Installment] = []
    remaining = balance
    while remaining > 0 and len(installments) < _MAX_PAYMENTS:
        interest = _money(remaining * monthly_rate)
        due = add_months(day_anchor, first_offset + len(installments))
        if payment >= remaining + interest:
            installments.append(Installment(due, interest, remaining, Decimal("0.00")))
            break
        principal = payment - interest
        if principal <= 0:
            # The payment does not cover the interest: the balance only grows, so there is no payoff.
            installments.append(Installment(due, interest, principal, remaining - principal))
            return installments[:1]
        remaining = _money(remaining - principal)
        installments.append(Installment(due, interest, principal, remaining))
    return installments


@dataclass(frozen=True)
class LoanTerms:
    principal: Decimal
    annual_rate: Decimal
    start_date: date
    term_months: int
    monthly_payment: Decimal
    balance_left: Decimal | None = None
    balance_as_of: date | None = None


@dataclass(frozen=True)
class LoanStatus:
    balance_left: Decimal
    principal_repaid: Decimal
    progress_percent: Decimal
    next_payment_date: date | None
    next_payment_interest: Decimal | None
    next_payment_principal: Decimal | None
    payoff_date: date | None
    payments_remaining: int | None
    interest_remaining: Decimal | None
    never_paid_off: bool


def _remaining_from(terms: "LoanTerms", today: date) -> tuple[Decimal, list[Installment]]:
    """The balance as of ``today`` and the installments still to come."""
    if terms.balance_left is not None and terms.balance_as_of is not None:
        start_balance, after = terms.balance_left, terms.balance_as_of
        first_due_offset = (after.year - terms.start_date.year) * 12 + after.month - terms.start_date.month
        first_due = add_months(terms.start_date, first_due_offset)
        if first_due <= after:
            first_due = add_months(terms.start_date, first_due_offset + 1)
    else:
        start_balance, first_due = terms.principal, add_months(terms.start_date, 1)
    schedule = build_schedule(start_balance, terms.annual_rate, terms.monthly_payment, first_due, terms.start_date)
    paid = [i for i in schedule if i.due <= today]
    future = [i for i in schedule if i.due > today]
    balance = paid[-1].balance_after if paid else start_balance
    if schedule and schedule[0].principal <= 0:
        return start_balance, schedule
    return balance, future


def loan_status(terms: "LoanTerms", today: date) -> LoanStatus:
    balance, future = _remaining_from(terms, today)
    never = bool(future) and future[0].principal <= 0
    repaid = max(terms.principal - balance, Decimal("0"))
    progress = _money(repaid / terms.principal * 100) if terms.principal > 0 else Decimal("0.00")
    nxt = future[0] if future else None
    return LoanStatus(
        balance_left=_money(balance),
        principal_repaid=_money(repaid),
        progress_percent=min(progress, Decimal("100.00")),
        next_payment_date=nxt.due if nxt else None,
        next_payment_interest=nxt.interest if nxt else None,
        next_payment_principal=nxt.principal if nxt else None,
        payoff_date=None if never or not future else future[-1].due,
        payments_remaining=None if never else len(future),
        interest_remaining=None if never else sum((i.interest for i in future), Decimal("0.00")),
        never_paid_off=never,
    )


def remaining_schedule(
    terms: "LoanTerms", today: date, extra_monthly: Decimal = Decimal("0"), lump: Decimal = Decimal("0"),
) -> tuple[Decimal, list[Installment]]:
    """The balance today and the installments still to come, optionally with ``extra_monthly`` on every installment
    and one ``lump`` paid today (the same scenario ``what_if`` compares). Empty when the loan never pays off."""
    balance, future = _remaining_from(terms, today)
    if not future or future[0].principal <= 0 or (extra_monthly == 0 and lump == 0):
        return balance, future
    reduced = balance - min(lump, balance)
    schedule = build_schedule(reduced, terms.annual_rate, terms.monthly_payment + extra_monthly, future[0].due, terms.start_date)
    return reduced, schedule


@dataclass(frozen=True)
class WhatIf:
    months_saved: int
    interest_saved: Decimal
    new_payoff_date: date | None
    fee: Decimal | None
    net_saving: Decimal | None
    fee_known: bool


def what_if(
    terms: "LoanTerms", today: date, extra_monthly: Decimal, lump: Decimal, fee_percent: Decimal | None,
) -> WhatIf:
    """What paying ``extra_monthly`` on top of every installment and/or one ``lump`` today changes.

    The fee applies to the lump only (the rate on early repayment); when the lender's fee is unknown the net saving
    is reported as None rather than guessed."""
    balance, future = _remaining_from(terms, today)
    base_interest = sum((i.interest for i in future), Decimal("0.00"))
    lump = min(lump, balance)
    reduced = balance - lump
    first_due = future[0].due if future else add_months(terms.start_date, 1)
    new_schedule = build_schedule(reduced, terms.annual_rate, terms.monthly_payment + extra_monthly, first_due, terms.start_date)
    new_interest = sum((i.interest for i in new_schedule), Decimal("0.00"))
    interest_saved = _money(base_interest - new_interest)
    if lump == 0:
        fee: Decimal | None = Decimal("0.00")
    else:
        fee = _money(lump * fee_percent / 100) if fee_percent is not None else None
    return WhatIf(
        months_saved=len(future) - len(new_schedule),
        interest_saved=interest_saved,
        new_payoff_date=new_schedule[-1].due if new_schedule else None,
        fee=fee,
        net_saving=interest_saved - fee if fee is not None else None,
        fee_known=fee is not None,
    )
