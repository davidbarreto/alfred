from datetime import date
from decimal import Decimal

from app.features.finance.loans.amortization import LoanTerms, add_months, build_schedule, loan_status, remaining_schedule, what_if

D = Decimal


def _terms(**overrides) -> LoanTerms:
    base = dict(
        principal=D("12000"), annual_rate=D("12"), start_date=date(2026, 1, 15), term_months=12,
        monthly_payment=D("1066.19"),
    )
    return LoanTerms(**{**base, **overrides})


class TestAddMonths:
    def test_clamps_to_month_end(self):
        assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)

    def test_crosses_year(self):
        assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)


class TestSchedule:
    def test_worked_example(self):
        # 12 000 at 12 % a year (1 % a month), 12 payments of 1 066.19: the textbook schedule.
        schedule = build_schedule(D("12000"), D("12"), D("1066.19"), date(2026, 2, 15), date(2026, 1, 15))

        assert len(schedule) == 12
        first = schedule[0]
        assert (first.due, first.interest, first.principal, first.balance_after) == (
            date(2026, 2, 15), D("120.00"), D("946.19"), D("11053.81"),
        )
        assert schedule[-1].balance_after == D("0.00")
        assert schedule[-1].due == date(2027, 1, 15)
        total_interest = sum(i.interest for i in schedule)
        assert D("794") < total_interest < D("795")

    def test_zero_rate_is_even_split(self):
        schedule = build_schedule(D("300"), D("0"), D("100"), date(2026, 2, 1), date(2026, 1, 1))

        assert [i.interest for i in schedule] == [D("0.00")] * 3
        assert schedule[-1].balance_after == D("0.00")

    def test_payment_below_interest_never_ends(self):
        schedule = build_schedule(D("12000"), D("12"), D("100"), date(2026, 2, 1), date(2026, 1, 1))

        assert len(schedule) == 1 and schedule[0].principal <= 0

    def test_nothing_to_pay(self):
        assert build_schedule(D("0"), D("12"), D("100"), date(2026, 2, 1), date(2026, 1, 1)) == []


class TestLoanStatus:
    def test_before_first_payment(self):
        status = loan_status(_terms(), date(2026, 1, 20))

        assert status.balance_left == D("12000.00")
        assert status.next_payment_date == date(2026, 2, 15)
        assert status.payments_remaining == 12
        assert status.progress_percent == D("0.00")

    def test_after_three_payments(self):
        status = loan_status(_terms(), date(2026, 4, 20))

        assert status.payments_remaining == 9
        assert status.next_payment_date == date(2026, 5, 15)
        assert status.balance_left == D("9132.95")
        assert status.principal_repaid == D("12000") - status.balance_left
        assert status.payoff_date == date(2027, 1, 15)

    def test_paid_off(self):
        status = loan_status(_terms(), date(2027, 6, 1))

        assert status.balance_left == D("0.00")
        assert status.next_payment_date is None
        assert status.payoff_date is None
        assert status.progress_percent == D("100.00")

    def test_statement_anchor_wins_over_principal(self):
        # The lender says 5 000.00 was left on 1 June: the schedule restarts from there, not from the principal.
        status = loan_status(_terms(balance_left=D("5000"), balance_as_of=date(2026, 6, 1)), date(2026, 6, 10))

        assert status.balance_left == D("5000.00")
        assert status.next_payment_date == date(2026, 6, 15)
        assert status.next_payment_interest == D("50.00")

    def test_payment_that_never_covers_interest(self):
        status = loan_status(_terms(monthly_payment=D("50")), date(2026, 3, 1))

        assert status.never_paid_off is True
        assert status.payoff_date is None and status.interest_remaining is None


class TestWhatIf:
    def test_extra_monthly_saves_time_and_interest(self):
        result = what_if(_terms(), date(2026, 1, 20), D("200"), D("0"), None)

        assert result.months_saved >= 1
        assert result.interest_saved > 0
        assert result.fee_known is True and result.net_saving == result.interest_saved

    def test_lump_with_known_fee_is_netted(self):
        no_fee = what_if(_terms(), date(2026, 1, 20), D("0"), D("3000"), D("0"))
        with_fee = what_if(_terms(), date(2026, 1, 20), D("0"), D("3000"), D("0.5"))

        assert with_fee.fee == D("15.00")
        assert with_fee.net_saving == no_fee.interest_saved - D("15.00")

    def test_lump_with_unknown_fee_has_no_net_saving(self):
        result = what_if(_terms(), date(2026, 1, 20), D("0"), D("3000"), None)

        assert result.fee_known is False
        assert result.fee is None and result.net_saving is None
        assert result.interest_saved > 0

    def test_lump_is_capped_at_the_balance(self):
        result = what_if(_terms(), date(2026, 1, 20), D("0"), D("999999"), D("0"))

        assert result.new_payoff_date is None
        assert result.months_saved == 12


TODAY = date(2026, 4, 20)


class TestRemainingSchedule:
    def test_matches_loan_status(self):
        balance, installments = remaining_schedule(_terms(), TODAY)

        status = loan_status(_terms(), TODAY)
        assert balance == status.balance_left
        assert len(installments) == status.payments_remaining
        assert installments[-1].due == status.payoff_date
        assert installments[-1].balance_after == D("0.00")

    def test_extra_monthly_shortens_it_like_the_what_if(self):
        _, base = remaining_schedule(_terms(), TODAY)
        _, faster = remaining_schedule(_terms(), TODAY, extra_monthly=D("200"))

        result = what_if(_terms(), TODAY, D("200"), D("0"), None)
        assert len(base) - len(faster) == result.months_saved
        assert faster[-1].due == result.new_payoff_date

    def test_lump_lowers_the_starting_balance_and_is_capped(self):
        balance, _ = remaining_schedule(_terms(), TODAY)

        reduced, schedule = remaining_schedule(_terms(), TODAY, lump=D("1000"))
        capped, empty = remaining_schedule(_terms(), TODAY, lump=D("999999"))

        assert reduced == balance - D("1000")
        assert schedule[0].balance_after < balance
        assert capped == D("0.00") and empty == []

    def test_payment_below_interest_is_left_alone(self):
        _, installments = remaining_schedule(_terms(monthly_payment=D("50")), TODAY, extra_monthly=D("10"))

        assert len(installments) == 1 and installments[0].principal <= 0
