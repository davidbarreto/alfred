from datetime import date, datetime, timedelta, timezone

from app.features.organizer.tasks.board import build_board
from app.features.organizer.tasks.schemas import TaskRead

WEDNESDAY = date(2026, 12, 30)
SUNDAY = date(2027, 1, 3)


def _task(id=1, **kwargs) -> TaskRead:
    defaults = dict(id=id, title=f"Task {id}", created_at=datetime(2026, 1, 1))
    defaults.update(kwargs)
    return TaskRead(**defaults)


def _board(*tasks, today=WEDNESDAY, last_done_on=None, skipped=None, last_done_at=None):
    dates = {task_id: [day] for task_id, day in (last_done_on or {}).items()}
    return build_board(list(tasks), dates, skipped or {}, last_done_at or {}, today)


def _place(task, **kwargs):
    """The (group name, item) the single task landed in."""
    board = _board(task, **kwargs)
    found = [(name, item) for name in type(board).model_fields for item in getattr(board, name)]
    assert len(found) == 1
    return found[0]


class TestOneOff:
    def test_due_on_is_the_deadline(self):
        group, item = _place(_task(deadline=datetime(2026, 12, 30, 18, 0)))
        assert (group, item.due_on, item.missed) == ("today", WEDNESDAY, False)

    def test_overdue_is_today_and_not_flagged_missed(self):
        group, item = _place(_task(deadline=datetime(2026, 12, 20)))
        assert (group, item.due_on, item.missed) == ("today", date(2026, 12, 20), False)

    def test_by_sunday_is_this_week(self):
        assert _place(_task(deadline=datetime(2027, 1, 3, 23, 59)))[0] == "this_week"

    def test_after_sunday_is_in_the_next_30_days(self):
        assert _place(_task(deadline=datetime(2027, 1, 4)))[0] == "next_30_days"

    def test_thirty_days_away_is_the_last_day_of_the_next_30(self):
        assert _place(_task(deadline=datetime(2027, 1, 29)))[0] == "next_30_days"
        assert _place(_task(deadline=datetime(2027, 1, 30)))[0] == "later"

    def test_undated_has_no_date(self):
        group, item = _place(_task())
        assert (group, item.due_on) == ("no_date", None)

    def test_undated_and_not_yet_available_is_placed_by_that_day(self):
        assert _place(_task(available_from=datetime(2027, 1, 10)))[0] == "next_30_days"
        assert _place(_task(available_from=datetime(2027, 2, 1)))[0] == "later"

    def test_undated_already_available_has_no_date(self):
        assert _place(_task(available_from=datetime(2026, 12, 1)))[0] == "no_date"

    def test_deadline_due_31_december_is_in_today_on_1_january(self):
        task = _task(deadline=datetime(2026, 12, 31, 12, 0))
        assert _place(task, today=date(2027, 1, 1))[0] == "today"

    def test_urgent_is_today(self):
        assert _place(_task(urgency="URGENT"))[0] == "today"

    def test_in_progress_is_today(self):
        assert _place(_task(status="DOING", deadline=datetime(2027, 3, 1)))[0] == "today"


class TestDaily:
    def test_due_today(self):
        group, item = _place(_task(recurrence_rule="RRULE:FREQ=DAILY"))
        assert (group, item.due_on, item.missed) == ("today", WEDNESDAY, False)

    def test_done_today(self):
        task = _task(recurrence_rule="RRULE:FREQ=DAILY", is_done_in_cycle=True)
        group, item = _place(task, last_done_on={1: WEDNESDAY})
        assert (group, item.last_done_on) == ("done", WEDNESDAY)


class TestWeeklyWithDays:
    def test_missed_scheduled_day(self):
        group, item = _place(_task(recurrence_rule="RRULE:FREQ=WEEKLY;BYDAY=SU"))
        assert (group, item.due_on, item.missed) == ("today", date(2026, 12, 27), True)

    def test_scheduled_today_is_not_missed(self):
        group, item = _place(_task(recurrence_rule="RRULE:FREQ=WEEKLY;BYDAY=WE"))
        assert (group, item.due_on, item.missed) == ("today", WEDNESDAY, False)

    def test_most_recent_of_several_days(self):
        item = _place(_task(recurrence_rule="RRULE:FREQ=WEEKLY;BYDAY=MO,TU,FR"))[1]
        assert item.due_on == date(2026, 12, 29)

    def test_day_before_creation_moves_to_the_next_scheduled_day(self):
        task = _task(recurrence_rule="RRULE:FREQ=WEEKLY;BYDAY=SA", created_at=datetime(2026, 12, 29))
        group, item = _place(task)
        assert (group, item.due_on, item.missed) == ("this_week", date(2027, 1, 2), False)

    def test_next_scheduled_day_can_be_next_week(self):
        task = _task(recurrence_rule="RRULE:FREQ=WEEKLY;BYDAY=MO", created_at=datetime(2026, 12, 29))
        group, item = _place(task)
        assert (group, item.due_on) == ("next_30_days", date(2027, 1, 4))

    def test_creation_day_is_read_in_local_time_across_dst(self):
        # 23:30 UTC on Saturday 28 March 2026 is still Saturday in Lisbon (UTC+0 until Sunday 01:00),
        # while 23:30 UTC on Sunday 29 March is already Monday 30 (UTC+1).
        rule = "RRULE:FREQ=WEEKLY;BYDAY=SU"
        saturday = _task(recurrence_rule=rule, created_at=datetime(2026, 3, 28, 23, 30, tzinfo=timezone.utc))
        monday = _task(recurrence_rule=rule, created_at=datetime(2026, 3, 29, 23, 30, tzinfo=timezone.utc))
        today = date(2026, 3, 30)
        assert _place(saturday, today=today)[1].due_on == date(2026, 3, 29)
        assert _place(monday, today=today)[1].due_on == date(2026, 4, 5)


class TestWeeklyWithoutDays:
    def test_due_on_sunday_and_in_this_week(self):
        group, item = _place(_task(recurrence_rule="RRULE:FREQ=WEEKLY"))
        assert (group, item.due_on, item.missed) == ("this_week", SUNDAY, False)

    def test_moves_to_today_on_sunday(self):
        group, item = _place(_task(recurrence_rule="RRULE:FREQ=WEEKLY"), today=SUNDAY)
        assert (group, item.due_on) == ("today", SUNDAY)


class TestMonthlyAndLonger:
    def test_without_deadline_due_last_day_of_month(self):
        group, item = _place(_task(recurrence_rule="RRULE:FREQ=MONTHLY"))
        assert (group, item.due_on) == ("this_week", date(2026, 12, 31))

    def test_last_day_of_month_is_today(self):
        task = _task(recurrence_rule="RRULE:FREQ=MONTHLY")
        assert _place(task, today=date(2027, 2, 28))[0] == "today"

    def test_with_deadline_uses_it(self):
        task = _task(recurrence_rule="RRULE:FREQ=YEARLY", deadline=datetime(2027, 6, 1))
        group, item = _place(task)
        assert (group, item.due_on) == ("later", date(2027, 6, 1))

    def test_every_n_months_without_deadline(self):
        item = _place(_task(recurrence_rule="RRULE:FREQ=MONTHLY;INTERVAL=3"))[1]
        assert item.due_on == date(2026, 12, 31)

    def test_monthly_done_this_month(self):
        task = _task(recurrence_rule="RRULE:FREQ=MONTHLY", is_done_in_cycle=True)
        assert _place(task, last_done_on={1: date(2026, 12, 2)})[0] == "done"

    def test_long_cycle_completed_today_is_done(self):
        task = _task(recurrence_rule="RRULE:FREQ=YEARLY", deadline=datetime(2027, 12, 30), is_done_in_cycle=True)
        assert _place(task, last_done_on={1: WEDNESDAY})[0] == "done"

    def test_long_cycle_is_later_from_the_day_after(self):
        task = _task(recurrence_rule="RRULE:FREQ=YEARLY", deadline=datetime(2027, 12, 29), is_done_in_cycle=True)
        group, item = _place(task, last_done_on={1: date(2026, 12, 29)})
        assert (group, item.due_on) == ("later", date(2027, 12, 29))

    def test_long_cycle_without_deadline_stays_done(self):
        task = _task(recurrence_rule="RRULE:FREQ=YEARLY", is_done_in_cycle=True)
        assert _place(task, last_done_on={1: date(2026, 6, 1)})[0] == "done"


class TestDoneOneOff:
    def test_completed_today(self):
        task = _task(status="DONE", completed_at=datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc))
        group, item = _place(task)
        assert (group, item.last_done_on, item.due_on) == ("done", WEDNESDAY, None)


class TestOrder:
    def test_open_groups_sort_by_urgency_then_due_on_then_priority(self):
        day = datetime(2026, 12, 29)
        board = _board(
            _task(1, deadline=day, priority="LOW"),
            _task(2, deadline=day, priority="HIGH"),
            _task(3, deadline=day - timedelta(days=1)),
            _task(4, urgency="URGENT"),
            _task(5, urgency="URGENT", deadline=day),
        )
        assert [t.id for t in board.today] == [5, 4, 3, 2, 1]

    def test_done_is_latest_first(self):
        def at(hour, day=30):
            return datetime(2026, 12, day, hour, tzinfo=timezone.utc)

        weekly = _task(1, recurrence_rule="RRULE:FREQ=WEEKLY", is_done_in_cycle=True)
        early = _task(2, status="DONE", completed_at=at(8))
        late = _task(3, status="DONE", completed_at=at(18))
        daily = _task(4, recurrence_rule="RRULE:FREQ=DAILY", is_done_in_cycle=True)
        board = _board(
            weekly, early, late, daily,
            last_done_on={1: date(2026, 12, 28), 4: WEDNESDAY},
            last_done_at={1: at(20, 28), 4: at(12)},
        )
        assert [t.id for t in board.done] == [3, 4, 2, 1]


class TestSkipped:
    def test_skipped_cycle_is_closed_but_keeps_the_last_real_completion(self):
        task = _task(recurrence_rule="RRULE:FREQ=DAILY", is_done_in_cycle=True, is_skipped_in_cycle=True)
        board = build_board([task], {1: [WEDNESDAY, date(2026, 12, 20)]}, {1: {WEDNESDAY}}, {}, WEDNESDAY)
        assert [t.last_done_on for t in board.done] == [date(2026, 12, 20)]

    def test_long_cycle_only_ever_skipped_moves_to_its_next_deadline(self):
        task = _task(recurrence_rule="RRULE:FREQ=YEARLY", deadline=datetime(2027, 12, 29), is_done_in_cycle=True)
        day = date(2026, 12, 29)
        board = build_board([task], {1: [day]}, {1: {day}}, {}, WEDNESDAY)
        assert [t.last_done_on for t in board.later] == [None]

    def test_cancelled_one_off_is_closed(self):
        task = _task(status="CANCELLED", completed_at=datetime(2026, 12, 30, 9, 0))
        group, item = _place(task)
        assert (group, item.last_done_on) == ("done", None)


class TestEstimateOrder:
    def test_shorter_first_among_equals_and_unestimated_last(self):
        board = _board(_task(1), _task(2, estimate_minutes=60), _task(3, estimate_minutes=10))
        assert [t.id for t in board.no_date] == [3, 2, 1]

    def test_priority_still_comes_before_the_estimate(self):
        board = _board(_task(1, estimate_minutes=5), _task(2, priority="HIGH", estimate_minutes=90))
        assert [t.id for t in board.no_date] == [2, 1]
