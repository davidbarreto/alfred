import pytest
from datetime import date, datetime
from unittest.mock import patch

from pydantic import ValidationError

from app.features.finance.imports.schemas import ImportRuleCreate, ImportRuleRead, ImportRuleUpdate
from app.features.finance.imports.tables import ImportRule
from app.features.finance.tags.tables import FinanceTag
from app.features.finance.transactions.schemas import resolve_period

FIXED_TODAY = date(2026, 6, 12)  # Friday


def _today(d=FIXED_TODAY):
    return patch("app.features.finance.transactions.schemas.local_today", return_value=d)


class TestResolvePeriodExplicitDates:
    def test_explicit_from_and_to_override_period(self):
        from_d = date(2026, 1, 1)
        to_d = date(2026, 1, 31)
        result = resolve_period("this month", from_d, to_d)
        assert result == (from_d, to_d)

    def test_explicit_dates_without_period(self):
        from_d = date(2026, 3, 5)
        to_d = date(2026, 3, 20)
        assert resolve_period(None, from_d, to_d) == (from_d, to_d)


class TestResolvePeriodAllTime:
    def test_runs_from_the_first_transaction_to_today(self):
        with _today():
            assert resolve_period("All Time", None, None, first_date=date(2019, 3, 4)) == (date(2019, 3, 4), FIXED_TODAY)

    def test_without_transactions_is_just_today(self):
        with _today():
            assert resolve_period("all time", None, None) == (FIXED_TODAY, FIXED_TODAY)

    def test_explicit_dates_still_win(self):
        assert resolve_period("all time", date(2026, 1, 1), date(2026, 1, 31), first_date=date(2019, 1, 1)) == (
            date(2026, 1, 1), date(2026, 1, 31))


class TestResolvePeriodKeywords:
    def test_this_month(self):
        with _today():
            start, end = resolve_period("this month", None, None)
        assert start == date(2026, 6, 1)
        assert end == date(2026, 6, 30)

    def test_current_month_alias(self):
        with _today():
            start, end = resolve_period("current month", None, None)
        assert start == date(2026, 6, 1)
        assert end == date(2026, 6, 30)

    def test_last_month(self):
        with _today():
            start, end = resolve_period("last month", None, None)
        assert start == date(2026, 5, 1)
        assert end == date(2026, 5, 31)

    def test_previous_month_alias(self):
        with _today():
            start, end = resolve_period("previous month", None, None)
        assert start == date(2026, 5, 1)
        assert end == date(2026, 5, 31)

    def test_this_week(self):
        with _today():
            start, end = resolve_period("this week", None, None)
        # 2026-06-12 is Friday (weekday=4), Monday is 2026-06-08
        assert start == date(2026, 6, 8)
        assert end == date(2026, 6, 14)

    def test_last_week(self):
        with _today():
            start, end = resolve_period("last week", None, None)
        assert start == date(2026, 6, 1)
        assert end == date(2026, 6, 7)

    def test_this_quarter(self):
        with _today():  # June -> Q2
            start, end = resolve_period("this quarter", None, None)
        assert start == date(2026, 4, 1)
        assert end == date(2026, 6, 30)

    def test_current_quarter_alias(self):
        with _today():
            start, end = resolve_period("current quarter", None, None)
        assert start == date(2026, 4, 1)
        assert end == date(2026, 6, 30)

    def test_this_quarter_q1(self):
        with _today(date(2026, 2, 10)):
            start, end = resolve_period("this quarter", None, None)
        assert start == date(2026, 1, 1)
        assert end == date(2026, 3, 31)

    def test_this_quarter_q4_wraps_year(self):
        with _today(date(2026, 11, 5)):
            start, end = resolve_period("this quarter", None, None)
        assert start == date(2026, 10, 1)
        assert end == date(2026, 12, 31)

    def test_this_semester_first_half(self):
        with _today():  # June -> H1
            start, end = resolve_period("this semester", None, None)
        assert start == date(2026, 1, 1)
        assert end == date(2026, 6, 30)

    def test_current_semester_alias(self):
        with _today():
            start, end = resolve_period("current semester", None, None)
        assert start == date(2026, 1, 1)
        assert end == date(2026, 6, 30)

    def test_this_semester_second_half(self):
        with _today(date(2026, 9, 15)):
            start, end = resolve_period("this semester", None, None)
        assert start == date(2026, 7, 1)
        assert end == date(2026, 12, 31)

    def test_this_year(self):
        with _today():
            start, end = resolve_period("this year", None, None)
        assert start == date(2026, 1, 1)
        assert end == date(2026, 12, 31)

    def test_last_year(self):
        with _today():
            start, end = resolve_period("last year", None, None)
        assert start == date(2025, 1, 1)
        assert end == date(2025, 12, 31)

    def test_today(self):
        with _today():
            start, end = resolve_period("today", None, None)
        assert start == FIXED_TODAY
        assert end == FIXED_TODAY

    def test_yesterday(self):
        with _today():
            start, end = resolve_period("yesterday", None, None)
        assert start == date(2026, 6, 11)
        assert end == date(2026, 6, 11)

    def test_current_week_alias(self):
        with _today():
            start, end = resolve_period("current week", None, None)
        assert start == date(2026, 6, 8)
        assert end == date(2026, 6, 14)

    def test_this_month_december_wraps_year(self):
        december = date(2026, 12, 15)
        with _today(december):
            start, end = resolve_period("this month", None, None)
        assert start == date(2026, 12, 1)
        assert end == date(2026, 12, 31)


class TestResolvePeriodDefault:
    def test_no_period_no_dates_returns_current_month(self):
        with _today():
            start, end = resolve_period(None, None, None)
        assert start == date(2026, 6, 1)
        assert end == date(2026, 6, 30)

    def test_unknown_period_keyword_falls_through_to_default(self):
        with _today():
            start, end = resolve_period("quarterly", None, None)
        assert start == date(2026, 6, 1)
        assert end == date(2026, 6, 30)


class TestResolvePeriodCustomCycle:
    def test_this_month_after_cycle_start(self):
        # Today (June 12) is after cycle_start_day=25 within June, so the active
        # cycle started on June 25... wait, 12 < 25, so it started in May.
        with _today():
            start, end = resolve_period("this month", None, None, cycle_start_day=25)
        assert start == date(2026, 5, 25)
        assert end == date(2026, 6, 24)

    def test_this_month_on_or_after_start_day(self):
        with _today(date(2026, 6, 27)):
            start, end = resolve_period("this month", None, None, cycle_start_day=25)
        assert start == date(2026, 6, 25)
        assert end == date(2026, 7, 24)

    def test_last_month_custom_cycle(self):
        with _today(date(2026, 6, 27)):
            start, end = resolve_period("last month", None, None, cycle_start_day=25)
        assert start == date(2026, 5, 25)
        assert end == date(2026, 6, 24)

    def test_default_cycle_start_day_matches_calendar_month(self):
        with _today():
            start, end = resolve_period("this month", None, None, cycle_start_day=1)
        assert start == date(2026, 6, 1)
        assert end == date(2026, 6, 30)


class TestImportRuleSchemas:
    def test_pattern_alone_is_enough(self):
        assert ImportRuleCreate(pattern="UBER").pattern == "UBER"

    def test_account_alone_is_enough_and_blank_pattern_becomes_none(self):
        rule = ImportRuleCreate(pattern="   ", account_id=3)
        assert rule.pattern is None

    def test_direction_alone_is_not_a_condition(self):
        with pytest.raises(ValidationError):
            ImportRuleCreate(direction="expense", tag_names=["work"])

    def test_dates_must_be_in_order(self):
        with pytest.raises(ValidationError):
            ImportRuleCreate(date_from=date(2026, 12, 23), date_to=date(2026, 12, 17))
        assert ImportRuleCreate(date_from=date(2026, 12, 17), date_to=date(2026, 12, 17)).date_to

    def test_tag_names_are_normalized_and_deduped(self):
        assert ImportRuleCreate(pattern="X", tag_names=["Travel", " travel", "", "Work"]).tag_names == ["travel", "work"]
        assert ImportRuleUpdate().tag_names is None

    def test_read_takes_tag_names_from_the_relationship(self):
        rule = ImportRule(id=1, pattern=None, account_id=3, mode="auto", position=0, created_at=datetime(2026, 11, 30))
        rule.tags = [FinanceTag(name="work"), FinanceTag(name="travel")]
        read = ImportRuleRead.model_validate(rule)
        assert read.tag_names == ["travel", "work"]
        assert read.account_id == 3
