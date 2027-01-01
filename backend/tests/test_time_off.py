from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.features.organizer.calendar_events.schemas import EventFilters
from app.features.organizer.calendar_events.service import CalendarEventService
from app.features.organizer.tasks.recurrence import compute_streak, missed_count
from app.features.organizer.time_off import service as time_off_service
from app.features.organizer.time_off.rules import TimeOff, excused_dates, is_pto_tag
from app.features.organizer.time_off.service import TimeOffService

_real_get = TimeOffService.get  # conftest replaces it for every test
MONDAY = date(2026, 3, 9)
TUESDAY = date(2026, 3, 10)


def _row(id=1, title="Standup", start=datetime(2026, 3, 9, 10), end=None, tags=("work",), rule=None, all_day=False):
    return SimpleNamespace(
        id=id, title=title, description=None, location=None, start_datetime=start, end_datetime=end or start,
        all_day=all_day, host=None, invitees=[], tags=list(tags), recurrence_rule=rule, timezone=None,
        notification_profile=None, availability=None, presence="in_person", travel_minutes=0, routine_id=None,
        place_id=None, skips=[], overrides=[],
    )


class TestRules:
    def test_only_the_exact_pto_tag_is_the_users_own(self):
        assert is_pto_tag("pto") and is_pto_tag("pto sam")
        assert not is_pto_tag("ptolemy")

    def test_reason_depends_on_the_tag(self):
        off = TimeOff(work_tag="job", work={MONDAY: "Leave"}, school={TUESDAY: "Break"})

        assert off.reason_for(["Job"], MONDAY) == "Leave"
        assert off.reason_for(["school"], TUESDAY) == "Break"
        assert off.reason_for(["job"], TUESDAY) is None
        assert off.reason_for(["school"], MONDAY) is None
        assert off.reason_for(["sport"], MONDAY) is None

    def test_excused_days_are_not_missed_and_keep_the_streak(self):
        rule = "FREQ=WEEKLY;BYDAY=MO,TU"
        excused = excused_dates(rule, {MONDAY, TUESDAY, date(2026, 3, 11)})

        assert excused == {MONDAY, TUESDAY}
        assert missed_count(rule, [*excused], date(2026, 3, 12)) == 0
        assert compute_streak([date(2026, 3, 3), *excused], rule, date(2026, 3, 12), excused) == 1

    def test_a_weekly_task_is_excused_only_by_a_whole_working_week(self):
        week = {date(2026, 3, d) for d in range(9, 14)}

        assert excused_dates("FREQ=WEEKLY", week) == {MONDAY}
        assert excused_dates("FREQ=WEEKLY", week - {TUESDAY}) == set()
        assert excused_dates("FREQ=DAILY", week) == week
        assert excused_dates("FREQ=MONTHLY", week) == set()


class TestLookup:
    async def _get(self, rows, holidays=()):
        time_off_service._holiday_cache.clear()
        provider = AsyncMock()
        provider.get_holidays.return_value = [SimpleNamespace(date=d, name=n) for d, n in holidays]
        service = TimeOffService(AsyncMock())
        service._events.get_events = AsyncMock(return_value=rows)
        service._settings.get_value = AsyncMock(return_value="")
        with patch.object(time_off_service, "get_planning_holiday_provider", return_value=provider):
            return await _real_get(service, MONDAY, date(2026, 3, 13))

    async def test_pto_school_breaks_and_public_holidays(self):
        rows = [
            _row(title="My leave", start=datetime(2026, 3, 6), end=datetime(2026, 3, 10, 23), tags=["pto"], all_day=True),
            _row(id=2, title="Break", start=datetime(2026, 3, 12), end=datetime(2026, 3, 12, 23),
                 tags=["school holidays"], all_day=True),
            _row(id=3, title="Sam away", start=datetime(2026, 3, 11), end=datetime(2026, 3, 11, 23),
                 tags=["pto sam"], all_day=True),
        ]

        off = await self._get(rows, holidays=[(date(2026, 3, 13), "Holiday")])

        assert off.work == {MONDAY: "My leave", TUESDAY: "My leave", date(2026, 3, 13): "Holiday"}
        assert off.school == {date(2026, 3, 12): "Break", date(2026, 3, 13): "Holiday"}
        assert off.work_tag == "work"

    async def test_holiday_failure_is_not_fatal(self):
        time_off_service._holiday_cache.clear()
        provider = AsyncMock()
        provider.get_holidays.side_effect = RuntimeError("down")
        with patch.object(time_off_service, "get_planning_holiday_provider", return_value=provider):
            assert await TimeOffService(AsyncMock())._public_holidays(MONDAY, TUESDAY) == {}


class TestEvents:
    async def _events(self, rows, **filters):
        service = CalendarEventService(provider=None, session=AsyncMock())
        service._repo.get_events = AsyncMock(return_value=rows)
        off = TimeOff(work_tag="work", work={MONDAY: "My leave"})
        with patch.object(TimeOffService, "get", AsyncMock(return_value=off)):
            return await service.get_events(
                EventFilters(start_from=datetime(2026, 3, 9), start_to=datetime(2026, 3, 16, 23), **filters)
            )

    async def test_recurring_work_occurrence_is_left_out_on_a_day_off(self):
        events = await self._events([_row(rule="FREQ=WEEKLY")])

        assert [e.start_datetime.date() for e in events] == [date(2026, 3, 16)]

    async def test_include_time_off_lists_it_with_the_reason(self):
        events = await self._events([_row(rule="FREQ=WEEKLY")], include_time_off=True)

        assert [e.time_off for e in events] == ["My leave", None]

    @pytest.mark.parametrize("row", [_row(), _row(tags=["sport"], rule="FREQ=WEEKLY;COUNT=1")])
    async def test_one_off_and_untagged_events_stay(self, row):
        assert len(await self._events([row])) == 1
