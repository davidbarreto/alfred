from datetime import date, datetime, timedelta

from dateutil.relativedelta import relativedelta

from app.shared.utils.timezone import local_timezone

_BYDAY_MAP = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def parse_byday(rule: str) -> list[int] | None:
    for part in rule.split(";"):
        if part.startswith("BYDAY="):
            days = [d.strip().upper() for d in part[len("BYDAY="):].split(",")]
            result = [_BYDAY_MAP[d] for d in days if d in _BYDAY_MAP]
            return result if result else None
    return None


# Long-cycle rules (yearly, every N > 1 months) are anchored on the task's deadline: they are due
# from a window before it (opened by `available_from`, else this lead) until completed.
DEFAULT_LEAD = timedelta(days=14)

Moment = datetime | date | None


def _local_date(value: Moment) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(local_timezone())
        return value.date()
    return value


def _period(rule: str, steps: int = 1) -> relativedelta | None:
    """The cycle length of a long-cycle rule (times `steps`), or None for daily/weekly/monthly."""
    interval = _interval(rule)
    if "FREQ=YEARLY" in rule:
        return relativedelta(years=interval * steps)
    if "FREQ=MONTHLY" in rule and interval > 1:
        return relativedelta(months=interval * steps)
    return None


def is_long_cycle(rule: str) -> bool:
    return _period(rule) is not None


def cycle_lead(deadline: Moment, available_from: Moment) -> timedelta:
    """How long before the deadline a long-cycle task's window opens."""
    due = _local_date(deadline)
    start = _local_date(available_from)
    if due is not None and start is not None and start <= due:
        return due - start
    return DEFAULT_LEAD


def is_due_today(rule: str, today: date, deadline: Moment = None, available_from: Moment = None) -> bool:
    if is_long_cycle(rule):
        due = _local_date(deadline)
        return due is None or today >= due - cycle_lead(deadline, available_from)
    if "FREQ=WEEKLY" in rule:
        byday = parse_byday(rule)
        if byday:
            return today.weekday() in byday
    return True


def is_done_in_cycle(
    rule: str, dates: list[date], today: date, deadline: Moment = None, available_from: Moment = None
) -> bool:
    """Whether a completion covers the current occurrence, from its most recent due
    date (inclusive) through today — e.g. a Sunday-only habit stays "done" through the
    following Saturday once completed, not just on the day it was actually checked off.

    A long-cycle task is done from its completion (which moved the deadline on) until the next
    window opens; inside the window only a completion made in that window counts."""
    if not dates:
        return False
    period = _period(rule)
    if period is not None:
        due = _local_date(deadline)
        if due is None:
            return any(today - period < d <= today for d in dates)
        window_start = due - cycle_lead(deadline, available_from)
        since = window_start if today >= window_start else window_start - period
        return any(since <= d <= today for d in dates)
    if "FREQ=WEEKLY" in rule:
        byday = parse_byday(rule)
        if byday:
            cycle_start = next(
                candidate
                for offset in range(7)
                if (candidate := today - timedelta(days=offset)).weekday() in byday
            )
            return any(cycle_start <= d <= today for d in dates)
        today_week = today.isocalendar()[:2]
        return any(d.isocalendar()[:2] == today_week for d in dates)
    if "FREQ=MONTHLY" in rule:
        return any((d.year, d.month) == (today.year, today.month) for d in dates)
    return today in dates


def compute_streak(dates: list[date], rule: str, today: date, skipped: set[date] = frozenset()) -> int:
    """Consecutive periods with a completion. `dates` closes periods, skips included: a period
    that was only skipped neither breaks the streak nor counts towards it."""
    if not dates:
        return 0
    sorted_dates = sorted(set(dates), reverse=True)

    if "FREQ=DAILY" in rule:
        if sorted_dates[0] < today - timedelta(days=1):
            return 0
        streak = 0
        expected = sorted_dates[0]
        for d in sorted_dates:
            if d == expected:
                streak += d not in skipped
                expected -= timedelta(days=1)
            else:
                break
        return streak

    elif "FREQ=WEEKLY" in rule:
        def _iso_week(d: date) -> tuple[int, int]:
            iso = d.isocalendar()
            return (iso[0], iso[1])

        weeks = sorted(set(_iso_week(d) for d in sorted_dates), reverse=True)
        if not weeks:
            return 0
        last_week = _iso_week(today - timedelta(weeks=1))
        if weeks[0] < last_week:
            return 0
        done = {_iso_week(d) for d in sorted_dates if d not in skipped}
        streak = 0
        yr, wk = weeks[0]
        for w_yr, w_wk in weeks:
            if (w_yr, w_wk) == (yr, wk):
                streak += (w_yr, w_wk) in done
                prev = date.fromisocalendar(yr, wk, 1) - timedelta(weeks=1)
                yr, wk = _iso_week(prev)
            else:
                break
        return streak

    elif "FREQ=MONTHLY" in rule:
        def _month_key(d: date) -> tuple[int, int]:
            return (d.year, d.month)

        months = sorted(set(_month_key(d) for d in sorted_dates), reverse=True)
        if not months:
            return 0
        first_of_month = today.replace(day=1)
        last_month = _month_key(first_of_month - timedelta(days=1))
        if months[0] < last_month:
            return 0
        done = {_month_key(d) for d in sorted_dates if d not in skipped}
        streak = 0
        yr, mo = months[0]
        for m_yr, m_mo in months:
            if (m_yr, m_mo) == (yr, mo):
                streak += (m_yr, m_mo) in done
                prev = date(yr, mo, 1) - timedelta(days=1)
                yr, mo = prev.year, prev.month
            else:
                break
        return streak

    else:
        return len([d for d in sorted_dates if d not in skipped])


def missed_count(rule: str, completions: list[date], today: date) -> int:
    completion_set = set(completions)

    if "FREQ=DAILY" in rule:
        return 0

    elif "FREQ=WEEKLY" in rule:
        week_start = today - timedelta(days=today.weekday())
        byday = parse_byday(rule)
        if byday:
            return sum(
                1
                for day_num in byday
                if (scheduled := week_start + timedelta(days=day_num)) < today
                and scheduled not in completion_set
            )
        else:
            if today.weekday() >= 4:
                return 0 if any(week_start <= d < today for d in completion_set) else 1
            return 0

    elif "FREQ=MONTHLY" in rule:
        if today.day >= 25:
            month_start = today.replace(day=1)
            return 0 if any(month_start <= d < today for d in completion_set) else 1
        return 0

    return 0


def is_pending_today(
    recurrence_rule: str | None,
    is_done_in_cycle: bool,
    today: date,
    deadline: Moment = None,
    available_from: Moment = None,
) -> bool:
    """False for a recurring task that is not scheduled today or already done this cycle."""
    if recurrence_rule is None:
        return True
    return is_due_today(recurrence_rule, today, deadline, available_from) and not is_done_in_cycle


def _interval(rule: str) -> int:
    for part in rule.split(";"):
        if part.startswith("INTERVAL="):
            try:
                return max(1, int(part[len("INTERVAL="):]))
            except ValueError:
                return 1
    return 1


def next_deadline(
    deadline: datetime, rule: str, completed_for: date, lead: timedelta = DEFAULT_LEAD
) -> datetime:
    """The deadline of the first cycle after the one `completed_for` belongs to, keeping the time of day.

    Steps forward from the stored deadline by the rule's period until it falls in a later day
    (daily, weekly with BYDAY), ISO week (weekly) or month (monthly) than the completed occurrence,
    so a bill paid early in October with a stale August deadline lands on the next month's day, not
    on the one just paid. Long-cycle rules step until the next cycle's window (`lead` before its
    deadline) starts after the completion, so paying in the window before the deadline counts.
    """
    if is_long_cycle(rule):
        steps = 0
        current = deadline
        while current.date() - lead <= completed_for:
            steps += 1
            current = deadline + _period(rule, steps)  # from the original: 29 Feb must not drift
        return current
    interval = _interval(rule)
    byday = parse_byday(rule) if "FREQ=WEEKLY" in rule else None
    current = deadline
    if "FREQ=MONTHLY" in rule:
        steps = 0
        while (current.year, current.month) <= (completed_for.year, completed_for.month):
            steps += 1
            current = deadline + relativedelta(months=interval * steps)  # from the original: day 31 must not drift
    elif "FREQ=WEEKLY" in rule and byday:
        while current.date() <= completed_for or current.weekday() not in byday:
            current += timedelta(days=1)
    elif "FREQ=WEEKLY" in rule:
        while current.isocalendar()[:2] <= completed_for.isocalendar()[:2]:
            current += timedelta(weeks=interval)
    else:
        while current.date() <= completed_for:
            current += timedelta(days=interval)
    return current


def previous_deadline(
    deadline: datetime, rule: str, completed_for: date, lead: timedelta = DEFAULT_LEAD
) -> datetime | None:
    """The deadline `next_deadline` moved on from when `completed_for` was completed, or None.

    Steps the deadline back one period and keeps the result only if completing `completed_for`
    from there lands exactly on `deadline`. Anything else (a deadline edited by hand since, a rule
    that cannot be stepped) returns None so an undo never invents a date.
    """
    if is_long_cycle(rule):
        candidate = deadline - _period(rule)
        return candidate if next_deadline(candidate, rule, completed_for, lead) == deadline else None
    interval = _interval(rule)
    byday = parse_byday(rule) if "FREQ=WEEKLY" in rule else None
    if "FREQ=MONTHLY" in rule:
        candidate = deadline - relativedelta(months=interval)
    elif "FREQ=WEEKLY" in rule and byday:
        candidate = deadline - timedelta(days=1)
        while candidate.weekday() not in byday:
            candidate -= timedelta(days=1)
    elif "FREQ=WEEKLY" in rule:
        candidate = deadline - timedelta(weeks=interval)
    else:
        candidate = deadline - timedelta(days=interval)
    return candidate if next_deadline(candidate, rule, completed_for) == deadline else None
