from datetime import date, datetime, time, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from freezegun import freeze_time

from app.features.organizer.time_off.rules import TimeOff
from app.features.organizer.time_off.service import TimeOffService
from app.features.organizer.calendar_events.schemas import EventRead
from app.features.organizer.travel_times.service import TravelNetwork
from app.features.organizer.routines.schemas import RoutineRead, RoutineStepRead
from app.features.organizer.tasks.schemas import TaskRead
from app.features.planning.schemas import PlanningSettingsRead
from app.features.briefing.schemas import HolidayItem
from app.features.planning.service import DayPlanService

_NOW = datetime(2026, 10, 1, 9, 0, tzinfo=timezone.utc)


def _settings(**kw) -> PlanningSettingsRead:
    defaults = dict(work_target_minutes=480, preferred_work_windows=[], work_tag="work", office_tag="office")
    defaults.update(kw)
    return PlanningSettingsRead(**defaults)


def _event(id, title, start, end, **kw) -> EventRead:
    return EventRead(id=id, title=title, start_datetime=start, end_datetime=end, **kw)


def _step(id, title, **kw) -> RoutineStepRead:
    defaults = dict(id=id, routine_id=1, position=id, title=title, created_at=_NOW, updated_at=_NOW)
    defaults.update(kw)
    return RoutineStepRead(**defaults)


def _routine(id=1, name="Routine", steps=None, **kw) -> RoutineRead:
    return RoutineRead(id=id, name=name, steps=steps or [], created_at=_NOW, updated_at=_NOW, **kw)


def _task(id, title="Task", **kw) -> TaskRead:
    defaults = dict(id=id, title=title, created_at=datetime(2026, 10, 10, 9, 0, tzinfo=timezone.utc))
    defaults.update(kw)
    return TaskRead(**defaults)


@pytest.fixture
def parts():
    events = AsyncMock()
    events.get_events.return_value = []
    routines = AsyncMock()
    routines.get_routines_by_ids.return_value = []
    routines.get_active_scheduled_routines.return_value = []
    routines.get_note_titles.return_value = {}
    tasks = AsyncMock()
    tasks.get_tasks.return_value = []
    study = AsyncMock()
    study.get_overview.return_value = SimpleNamespace(active=[], backlog=[])
    study_today = AsyncMock()
    study_today.get_today.return_value = SimpleNamespace(
        mode="normal", reason=None, minutes=25, review_due=["Guitar"],
        items=[SimpleNamespace(item_id=5, description="Spider", minutes=15, track_name="Guitar", kind="drill"),
               SimpleNamespace(item_id=6, description="Scales", minutes=10, track_name="Guitar", kind="drill")],
    )
    language = AsyncMock()
    language.get_daily_progress.return_value = []
    shopping = AsyncMock()
    shopping.list_items.return_value = []
    shopping.list_due_recurrences.return_value = []
    shopping.category_names.return_value = {1: "groceries", 2: "pharmacy"}
    settings = AsyncMock()
    settings.get.return_value = _settings()
    saved = AsyncMock()
    saved.get_saved.return_value = []
    activities = AsyncMock()
    activities.get_suggestions.return_value = []
    trips = AsyncMock()
    trips.get_trips.return_value = []
    holidays = AsyncMock()
    holidays.get_holidays.return_value = []
    travel_times = AsyncMock()
    travel_times.network.return_value = TravelNetwork(names={}, home_id=None, routes=[])
    return SimpleNamespace(
        events=events, routines=routines, tasks=tasks, study=study, study_today=study_today, language=language, shopping=shopping,
        settings=settings, saved=saved, activities=activities, trips=trips, holidays=holidays,
        travel_times=travel_times,
    )


def _shopping_item(category_id):
    return SimpleNamespace(category_id=category_id)


@pytest.fixture
def service(parts):
    return DayPlanService(
        event_service=parts.events, routine_service=parts.routines, task_service=parts.tasks,
        study_service=parts.study, study_today_service=parts.study_today, language_service=parts.language, shopping_service=parts.shopping,
        settings_service=parts.settings, saved_plan_service=parts.saved, activity_service=parts.activities,
        trip_service=parts.trips, holiday_provider=parts.holidays, travel_time_service=parts.travel_times, time_off_service=TimeOffService(AsyncMock()),
    )


def _dump(plan) -> dict:
    return plan.model_dump(mode="json", exclude_none=True)


@freeze_time("2026-10-21 08:00:00")  # 09:00 in Lisbon
class TestSingleDay:
    async def test_basic_shape(self, service):
        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert plan["date"] == "2026-10-21"
        assert plan["timezone"] == "Europe/Lisbon"
        assert plan["timeline"] == [] and plan["routine_blocks"] == [] and plan["all_day"] == []
        assert "days" not in plan
        assert plan["work"] == {"target_minutes": 480, "committed_minutes": 0, "remaining_minutes": 480}
        assert plan["preferences"] == {
            "work_target_minutes": 480, "default_travel_minutes": 30, "walk_tolerance_minutes": 10,
        }
        assert "shopping" not in plan and "office" not in plan and "saved_plan" not in plan

    async def test_defaults_to_today_in_the_local_zone(self, service):
        plan = await service.get_plan()
        assert plan.date == "2026-10-21"

    async def test_requests_events_for_exactly_the_requested_window(self, service, parts):
        await service.get_plan(date(2026, 10, 21), days=3)
        filters = parts.events.get_events.call_args_list[0].args[0]
        assert filters.start_from == datetime(2026, 10, 21, 0, 0)
        assert filters.start_to == datetime(2026, 10, 23, 23, 59, 59)

    async def test_timeline_work_and_all_day(self, service, parts):
        parts.events.get_events.return_value = [
            _event(1, "Standup", datetime(2026, 10, 21, 10, 0), datetime(2026, 10, 21, 10, 30), tags=["work"],
                   presence="remote_home"),
            _event(2, "Call", datetime(2026, 10, 21, 14, 0), datetime(2026, 10, 21, 15, 0), tags=["work"],
                   presence="remote_home"),
            _event(3, "Card due", datetime(2026, 10, 21, 0, 0), datetime(2026, 10, 21, 23, 59, 59), all_day=True),
        ]
        parts.settings.get.return_value = _settings(preferred_work_windows=["10:00-14:00"])

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert [i["title"] for i in plan["timeline"]] == ["Standup", "Call"]
        assert plan["all_day"] == [{"title": "Card due", "event_id": 3}]
        assert plan["work"] == {
            "target_minutes": 480, "committed_minutes": 90, "remaining_minutes": 390,
            "preferred_windows": ["10:00-14:00"],
        }

    async def test_work_minutes_argument_overrides_the_target(self, service):
        plan = _dump(await service.get_plan(date(2026, 10, 21), work_minutes=0))
        assert plan["work"]["target_minutes"] == 0 and plan["work"]["remaining_minutes"] == 0

    async def test_non_workdays_have_no_work_target(self, service):
        plan = _dump(await service.get_plan(date(2026, 10, 23), days=3))  # Fri, Sat, Sun

        assert [d["work"]["target_minutes"] for d in plan["days"]] == [480, 0, 0]

    async def test_workdays_setting_and_override_decide_the_target(self, service, parts):
        parts.settings.get.return_value = _settings(workdays=["sat"])

        weekend = _dump(await service.get_plan(date(2026, 10, 24)))
        forced = _dump(await service.get_plan(date(2026, 10, 21), work_minutes=120))

        assert weekend["work"]["target_minutes"] == 480
        assert forced["work"]["target_minutes"] == 120

    async def test_event_routine_expands_around_the_event(self, service, parts):
        parts.events.get_events.return_value = [
            _event(7, "Class", datetime(2026, 10, 21, 20, 0), datetime(2026, 10, 21, 21, 0), routine_id=1, travel_minutes=25),
        ]
        parts.routines.get_routines_by_ids.return_value = [
            _routine(1, "Dinner", steps=[_step(101, "Prepare", anchor="start", offset_minutes=-120, duration_minutes=40, checklist_note_id=26)])
        ]
        parts.routines.get_note_titles.return_value = {26: "Dinner checklist"}

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert [(i["kind"], i["start"][11:16]) for i in plan["timeline"]] == [
            ("routine_step", "18:00"), ("travel", "19:35"), ("event", "20:00"), ("travel", "21:00"),
        ]
        assert plan["timeline"][0]["checklist_note_title"] == "Dinner checklist"
        parts.routines.get_routines_by_ids.assert_awaited_once_with([1])

    async def test_scheduled_routine_appears_without_any_event(self, service, parts):
        parts.routines.get_active_scheduled_routines.return_value = [
            _routine(
                2, "Morning", recurrence_rule="FREQ=DAILY", starts_on=date(2026, 10, 1),
                steps=[
                    _step(110, "Shower", duration_minutes=15, window_start=time(7, 30), window_end=time(9, 0), context="home"),
                    _step(120, "Lunch", duration_minutes=45, window_start=time(13, 0), window_end=time(13, 45)),
                ],
            )
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert plan["timeline"] == []
        assert plan["routine_blocks"] == [
            {"routine": "Morning", "routine_step_id": 110, "title": "Shower", "duration_minutes": 15,
             "window": "07:30-09:00", "context": "home"},
            {"routine": "Morning", "routine_step_id": 120, "title": "Lunch", "duration_minutes": 45,
             "window": "13:00-13:45", "fixed": True},
        ]

    async def test_scheduled_routine_skips_days_its_rule_excludes(self, service, parts):
        parts.routines.get_active_scheduled_routines.return_value = [
            _routine(2, "Mondays", recurrence_rule="FREQ=WEEKLY;BYDAY=MO", starts_on=date(2026, 10, 1),
                     steps=[_step(1, "Plan week", window_start=time(9), window_end=time(10), duration_minutes=30)])
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))  # a Wednesday
        assert plan["routine_blocks"] == []

    async def test_invalid_stored_rule_becomes_a_warning_not_a_crash(self, service, parts):
        parts.routines.get_active_scheduled_routines.return_value = [
            _routine(2, "Broken", recurrence_rule="FREQ=SOMETIMES", starts_on=date(2026, 10, 1))
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert any("Broken" in w and "invalid recurrence rule" in w for w in plan["warnings"])

    async def test_overlaps_are_reported_in_warnings(self, service, parts):
        parts.events.get_events.return_value = [
            _event(1, "A", datetime(2026, 10, 21, 10, 0), datetime(2026, 10, 21, 11, 0)),
            _event(2, "B", datetime(2026, 10, 21, 10, 30), datetime(2026, 10, 21, 11, 30)),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert any("overlaps" in w for w in plan["warnings"])


@freeze_time("2026-10-21 08:00:00")
class TestMultiDay:
    async def test_three_days_return_three_timelines(self, service, parts):
        parts.events.get_events.return_value = [
            _event(1, "Mon", datetime(2026, 10, 21, 10, 0), datetime(2026, 10, 21, 11, 0)),
            _event(2, "Thu", datetime(2026, 10, 22, 10, 0), datetime(2026, 10, 22, 11, 0)),
            _event(3, "Fri", datetime(2026, 10, 23, 10, 0), datetime(2026, 10, 23, 11, 0)),
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21), days=3))

        assert "timeline" not in plan and "work" not in plan
        assert [d["date"] for d in plan["days"]] == ["2026-10-21", "2026-10-22", "2026-10-23"]
        assert [[i["title"] for i in d["timeline"] if i["kind"] == "event"] for d in plan["days"]] == [
            ["Mon"], ["Thu"], ["Fri"],
        ]
        assert all("work" in d for d in plan["days"])

    async def test_daily_recurring_task_appears_once_with_three_due_dates(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(240, "Daily practice", recurrence_rule="FREQ=DAILY", estimate_minutes=10, context="home", tags=["music"]),
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21), days=3))

        assert len(plan["recurring_tasks"]) == 1
        assert plan["recurring_tasks"][0]["due_dates"] == ["2026-10-21", "2026-10-22", "2026-10-23"]
        assert plan["recurring_tasks"][0]["tags"] == ["music"]


@freeze_time("2026-10-25 12:00:00")
class TestDstDay:
    async def test_25_hour_day_computes_correct_work_durations(self, service, parts):
        parts.events.get_events.return_value = [
            _event(1, "Night shift", datetime(2026, 10, 25, 0, 0), datetime(2026, 10, 25, 3, 0), tags=["work"],
                   travel_minutes=0, presence="remote_anywhere"),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 25)))
        assert plan["work"]["committed_minutes"] == 240
        assert plan["timeline"][0]["start"] == "2026-10-25T00:00:00+01:00"
        assert plan["timeline"][0]["end"] == "2026-10-25T03:00:00+00:00"


@freeze_time("2026-10-21 08:00:00")  # Wednesday 09:00 Lisbon
class TestTaskSections:
    async def test_tasks_are_partitioned(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(1, "Overdue", deadline=datetime(2026, 10, 20, 18, 0), urgency="URGENT", priority="HIGH"),
            _task(2, "Due soon", deadline=datetime(2026, 10, 23, 23, 59)),
            _task(3, "Due today later", deadline=datetime(2026, 10, 21, 18, 0)),
            _task(4, "Due today but past", deadline=datetime(2026, 10, 21, 8, 0)),
            _task(5, "Far future", deadline=datetime(2026, 12, 1, 10, 0)),
            _task(6, "Backlog", priority="LOW", tags=["home"]),
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert [t["id"] for t in plan["overdue_tasks"]] == [1, 4]
        assert [t["id"] for t in plan["due_tasks"]] == [3, 2]
        assert [t["id"] for t in plan["backlog_tasks"]] == [6]
        assert plan["overdue_tasks"][0]["deadline"] == "2026-10-20T18:00:00+01:00"
        assert plan["overdue_tasks"][0]["urgency"] == "URGENT"
        assert plan["backlog_tasks"][0]["tags"] == ["home"]
        assert plan["backlog_tasks"][0]["created_at"] == "2026-10-10T10:00:00+01:00"

    async def test_future_week_plan_treats_pre_range_deadlines_as_overdue(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(1, "Due before the week", deadline=datetime(2026, 10, 27, 12, 0)),
            _task(2, "Due in the week", deadline=datetime(2026, 11, 3, 12, 0)),
        ]
        plan = _dump(await service.get_plan(date(2026, 11, 2), days=7))
        assert [t["id"] for t in plan["overdue_tasks"]] == [1]
        assert [t["id"] for t in plan["due_tasks"]] == [2]

    async def test_task_available_after_the_range_is_left_out(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(1, "Weekend job", available_from=datetime(2026, 10, 24, 0, 0)),
            _task(2, "Available soon", available_from=datetime(2026, 10, 21, 15, 0)),
        ]
        today_only = _dump(await service.get_plan(date(2026, 10, 21)))
        assert [t["id"] for t in today_only["backlog_tasks"]] == [2]
        assert today_only["backlog_tasks"][0]["available_from"] == "2026-10-21T15:00:00+01:00"

        week = _dump(await service.get_plan(date(2026, 10, 21), days=7))
        assert [t["id"] for t in week["backlog_tasks"]] == [1, 2]

    async def test_backlog_is_capped_in_repository_order(self, service, parts):
        parts.tasks.get_tasks.return_value = [_task(i) for i in range(1, 41)]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert [t["id"] for t in plan["backlog_tasks"]] == list(range(1, 31))
        assert "Backlog: showing 30 of 40 tasks (by urgency, priority, newest first)." in plan["warnings"]

    async def test_backlog_under_the_cap_has_no_truncation_warning(self, service, parts):
        parts.tasks.get_tasks.return_value = [_task(i) for i in range(1, 31)]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert not [w for w in plan["warnings"] if w.startswith("Backlog: showing")]

    async def test_old_backlog_tasks_are_named_oldest_first(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(1, "Fresh", created_at=datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc)),
            _task(2, "Old", created_at=datetime(2026, 8, 10, 9, 0, tzinfo=timezone.utc)),
            _task(3, "Oldest", created_at=datetime(2026, 7, 14, 9, 0, tzinfo=timezone.utc)),
            _task(4, "Old but dated", deadline=datetime(2026, 10, 22, 18, 0),
                  created_at=datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert (
            "Tasks 3, 2 have been in the backlog over 60 days (oldest: task 3, 98 days): "
            "plan it, give it a deadline or cancel it."
        ) in plan["warnings"]

    async def test_old_backlog_beyond_the_cap_is_still_counted(self, service, parts):
        old = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
        parts.tasks.get_tasks.return_value = [_task(i) for i in range(1, 31)] + [
            _task(i, created_at=old) for i in range(31, 41)
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert (
            "10 tasks have been in the backlog over 60 days (oldest: task 31, 111 days): "
            "plan it, give it a deadline or cancel it."
        ) in plan["warnings"]

    async def test_weekly_byday_task_only_on_its_days(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(9, "Trash", recurrence_rule="FREQ=WEEKLY;BYDAY=WE,SA"),
            _task(10, "Mondays only", recurrence_rule="FREQ=WEEKLY;BYDAY=MO"),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21), days=7))
        assert [(t["id"], t["due_dates"]) for t in plan["recurring_tasks"]] == [(9, ["2026-10-21", "2026-10-24"]), (10, ["2026-10-26"])]

    async def test_recurring_task_already_done_today_drops_today(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(9, "Daily habit", recurrence_rule="FREQ=DAILY", is_done_in_cycle=True),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21), days=2))
        assert plan["recurring_tasks"][0]["due_dates"] == ["2026-10-22"]

    async def test_recurring_task_with_nothing_left_is_omitted(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(9, "Daily habit", recurrence_rule="FREQ=DAILY", is_done_in_cycle=True),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["recurring_tasks"] == []

    async def test_flexible_cadence_tasks_are_flagged_instead_of_dated(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(11, "Monthly review", recurrence_rule="FREQ=MONTHLY"),
            _task(12, "Done this month", recurrence_rule="FREQ=MONTHLY", is_done_in_cycle=True),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21), days=3))
        assert [(t["id"], t["flexible"]) for t in plan["recurring_tasks"]] == [(11, True)]
        assert "due_dates" not in plan["recurring_tasks"][0]

    async def test_yearly_tasks_show_only_inside_their_window(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(13, "Road tax", recurrence_rule="FREQ=YEARLY", deadline=datetime(2027, 5, 25)),
            _task(14, "Insurance", recurrence_rule="FREQ=YEARLY", deadline=datetime(2026, 10, 30)),
            _task(15, "Renewed", recurrence_rule="FREQ=YEARLY", deadline=datetime(2026, 10, 30), is_done_in_cycle=True),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21), days=3))
        assert [(t["id"], t["flexible"]) for t in plan["recurring_tasks"]] == [(14, True)]

    async def test_missing_estimate_and_context_produce_grouped_warnings(self, service, parts):
        parts.tasks.get_tasks.return_value = [
            _task(1, "Nothing known", deadline=datetime(2026, 10, 22, 10, 0)),
            _task(2, "Has estimate", estimate_minutes=10),
            _task(3, "Has context", context="home"),
            _task(4, "Complete", estimate_minutes=10, context="phone"),
        ]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["warnings"] == [
            "Task 1 has no estimate and no context; assumed 30 min / anywhere.",
            "Task 3 has no estimate; assumed 30 min.",
            "Task 2 has no context; assumed anywhere.",
        ]

    async def test_many_tasks_without_estimate_are_counted_not_listed(self, service, parts):
        parts.tasks.get_tasks.return_value = [_task(i, context="home") for i in range(1, 27)]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["warnings"] == ["26 tasks have no estimate; assumed 30 min."]

    async def test_assumed_values_are_never_stored_or_shown_as_data(self, service, parts):
        parts.tasks.get_tasks.return_value = [_task(1)]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert "estimate_minutes" not in plan["backlog_tasks"][0]
        assert "context" not in plan["backlog_tasks"][0]


@freeze_time("2026-10-21 08:00:00")
class TestOtherSections:
    async def test_office_section_off_by_default(self, service, parts):
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert "office" not in plan
        assert parts.events.get_events.await_count == 1

    async def test_office_section_counts_the_week(self, service, parts):
        parts.settings.get.return_value = _settings(office_days_per_week=4, office_min_minutes=60)
        parts.events.get_events.side_effect = [
            [],
            [
                _event(1, "Office", datetime(2026, 10, 19, 9, 0), datetime(2026, 10, 19, 17, 0), tags=["office"]),
                _event(2, "Short", datetime(2026, 10, 20, 9, 0), datetime(2026, 10, 20, 9, 20), tags=["office"]),
            ],
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert plan["office"] == {"goal_per_week": 4, "min_minutes": 60, "planned_this_week": 1, "days_left_in_week": 5}
        office_filters = parts.events.get_events.call_args_list[1].args[0]
        assert office_filters.tags == ["office"]
        assert office_filters.start_from == datetime(2026, 10, 19, 0, 0)
        assert office_filters.start_to == datetime(2026, 10, 25, 23, 59, 59)

    async def test_study_section_caps_items_and_skips_done_ones(self, service, parts):
        items = [SimpleNamespace(id=i, description=f"Item {i}", done=(i == 1)) for i in range(1, 9)]
        plan_orm = SimpleNamespace(id=3, title="Graphs", goal="Pass", priority="high", tags=["algo"], items=items)
        empty = SimpleNamespace(id=4, title="Done", goal="x", priority="low", tags=[], items=[SimpleNamespace(id=9, description="d", done=True)])
        parts.study.get_overview.return_value = SimpleNamespace(active=[plan_orm, empty], backlog=[])
        parts.language.get_daily_progress.return_value = [
            SimpleNamespace(track_code="es", daily_quota=20, completed_today=8, quota_met=False),
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert len(plan["study"]["plans"]) == 1
        summary = plan["study"]["plans"][0]
        assert (summary["plan_id"], summary["goal"], summary["tags"]) == (3, "Pass", ["algo"])
        assert [i["item_id"] for i in summary["open_items"]] == [2, 3, 4, 5, 6]
        assert plan["study"]["language"] == [{"track": "es", "daily_quota": 20, "done_today": 8, "quota_met": False}]

    async def test_shopping_section_summarises_pending_and_due(self, service, parts):
        parts.shopping.list_items.return_value = [_shopping_item(1)] * 10 + [_shopping_item(2)] * 2
        parts.shopping.list_due_recurrences.return_value = [object()] * 3
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["shopping"] == {
            "pending_items": 12, "due_recurring": 3, "suggested_run": {"estimate_minutes": 45, "context": "out"},
            "by_category": {"groceries": 10, "pharmacy": 2},
        }

    async def test_shopping_counts_list_the_largest_category_first(self, service, parts):
        parts.shopping.list_items.return_value = [_shopping_item(2)] + [_shopping_item(1)] * 3
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert list(plan["shopping"]["by_category"]) == ["groceries", "pharmacy"]

    async def test_shopping_items_without_a_known_category_count_as_other(self, service, parts):
        parts.shopping.list_items.return_value = [_shopping_item(None), _shopping_item(99)]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["shopping"]["by_category"] == {"other": 2}

    async def test_only_due_recurrences_skip_the_category_lookup(self, service, parts):
        parts.shopping.list_due_recurrences.return_value = [object()]
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["shopping"]["by_category"] == {}
        parts.shopping.category_names.assert_not_awaited()

    async def test_plan_list_settings_take_effect(self, service, parts):
        parts.settings.get.return_value = _settings(
            study_items_per_plan=2, shopping_run_minutes=20, assumed_estimate_minutes=15, backlog_stale_days=120,
        )
        items = [SimpleNamespace(id=i, description=f"Item {i}", done=False) for i in range(1, 6)]
        parts.study.get_overview.return_value = SimpleNamespace(
            active=[SimpleNamespace(id=3, title="Graphs", goal="Pass", priority="high", tags=[], items=items)],
            backlog=[], 
        )
        parts.shopping.list_items.return_value = [_shopping_item(1)]
        parts.tasks.get_tasks.return_value = [
            _task(1, "Old", context="home", created_at=datetime(2026, 7, 14, 9, 0, tzinfo=timezone.utc)),
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert [i["item_id"] for i in plan["study"]["plans"][0]["open_items"]] == [1, 2]
        assert plan["shopping"]["suggested_run"]["estimate_minutes"] == 20
        assert "Task 1 has no estimate; assumed 15 min." in plan["warnings"]
        assert not [w for w in plan["warnings"] if "been in the backlog" in w]

    async def test_due_lookahead_setting_widens_the_due_list(self, service, parts):
        parts.tasks.get_tasks.return_value = [_task(1, "Later", deadline=datetime(2026, 10, 28, 10, 0))]
        assert _dump(await service.get_plan(date(2026, 10, 21)))["due_tasks"] == []

        parts.settings.get.return_value = _settings(due_lookahead_days=7)
        assert [t["id"] for t in _dump(await service.get_plan(date(2026, 10, 21)))["due_tasks"]] == [1]

    async def test_shopping_section_omitted_when_nothing_to_buy(self, service):
        assert "shopping" not in _dump(await service.get_plan(date(2026, 10, 21)))

    async def test_preferences_only_include_what_is_set(self, service, parts):
        parts.settings.get.return_value = _settings(wake_time="07:30", sleep_time="23:30", preferred_work_windows=["10:00-14:00"])
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["preferences"] == {
            "wake_time": "07:30", "sleep_time": "23:30", "work_target_minutes": 480,
            "preferred_work_windows": ["10:00-14:00"], "default_travel_minutes": 30, "walk_tolerance_minutes": 10,
        }

    async def test_travel_times_are_part_of_the_preferences(self, service, parts):
        parts.settings.get.return_value = _settings(travel_times=[
            {"place": "office", "mode": "metro", "minutes": 50},
            {"origin": "office", "place": "school", "mode": "car", "minutes": 20},
        ])
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["preferences"]["travel_times"] == [
            {"origin": "home", "place": "office", "mode": "metro", "minutes": 50},
            {"origin": "office", "place": "school", "mode": "car", "minutes": 20},
        ]

    async def test_conventions_are_part_of_the_preferences(self, service, parts):
        parts.settings.get.return_value = _settings(conventions="Home by 14:00")
        plan = _dump(await service.get_plan(date(2026, 10, 21)))
        assert plan["preferences"]["conventions"] == "Home by 14:00"


@freeze_time("2026-10-21 08:00:00")
class TestSavedPlanSection:
    async def test_saved_plan_is_included_for_the_requested_dates(self, service, parts):
        from app.features.planning.saved_plans.schemas import SavedDayPlanRead

        parts.saved.get_saved.return_value = [
            SavedDayPlanRead(
                id=5, plan_date=date(2026, 10, 21), version=2, notes="Light day", source="mcp",
                created_at=_NOW, updated_at=_NOW,
                items=[{"start": "2026-10-21T09:00:00+01:00", "end": "2026-10-21T10:00:00+01:00", "kind": "task",
                        "ref_id": 4, "title": "Write", "note": None}],
            )
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21), days=3))

        parts.saved.get_saved.assert_awaited_once_with(date(2026, 10, 21), date(2026, 10, 23))
        assert plan["saved_plan"] == [{
            "plan_date": "2026-10-21", "version": 2, "notes": "Light day",
            "items": [{"start": "2026-10-21T09:00:00+01:00", "end": "2026-10-21T10:00:00+01:00", "kind": "task",
                       "ref_id": 4, "title": "Write"}],
        }]

    async def test_no_saved_plan_means_the_section_is_omitted(self, service):
        assert "saved_plan" not in _dump(await service.get_plan(date(2026, 10, 21)))


def _saved_day(items) -> "SavedDayPlanRead":
    from app.features.planning.saved_plans.schemas import SavedDayPlanRead

    return SavedDayPlanRead(
        id=5, plan_date=date(2026, 10, 21), version=1, source="mcp", created_at=_NOW, updated_at=_NOW, items=items,
    )


def _block(start, end, kind="task", ref_id=4):
    return {"start": start, "end": end, "kind": kind, "ref_id": ref_id, "title": "Block", "note": None}


@freeze_time("2026-10-21 08:00:00")
class TestWorkTaskBlocks:
    async def test_saved_work_task_blocks_count_as_committed(self, service, parts):
        parts.events.get_events.return_value = [
            _event(1, "Standup", datetime(2026, 10, 21, 10, 0), datetime(2026, 10, 21, 10, 30), tags=["work"]),
        ]
        parts.tasks.get_task.return_value = _task(4, tags=["Work", "training"])
        parts.saved.get_saved.return_value = [_saved_day([_block("2026-10-21T14:00:00+01:00", "2026-10-21T16:00:00+01:00")])]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert plan["work"]["committed_minutes"] == 150
        assert plan["work"]["remaining_minutes"] == 330

    async def test_a_day_off_has_no_work_target_and_no_work_tasks(self, service, parts):
        parts.tasks.get_tasks.return_value = [_task(4, "Report", tags=["work"]), _task(5, "Garden")]
        off = TimeOff(work_tag="work", work={date(2026, 10, 21): "Leave"})

        with patch.object(TimeOffService, "get", AsyncMock(return_value=off)):
            plan = _dump(await service.get_plan(date(2026, 10, 21)))
            week = _dump(await service.get_plan(date(2026, 10, 21), days=2))

        assert plan["work"]["target_minutes"] == 0
        assert [t["id"] for t in plan["backlog_tasks"]] == [5]
        # With a working day in the range the task can still be placed on it.
        assert [t["id"] for t in week["backlog_tasks"]] == [4, 5]

    async def test_work_blocks_count_without_a_task(self, service, parts):
        parts.saved.get_saved.return_value = [_saved_day([
            _block("2026-10-21T09:00:00+01:00", "2026-10-21T11:00:00+01:00", kind="work", ref_id=None),
        ])]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert plan["work"]["committed_minutes"] == 120
        parts.tasks.get_task.assert_not_awaited()

    async def test_missed_blocks_do_not_count(self, service, parts):
        parts.tasks.get_task.return_value = _task(4, tags=["work"])
        parts.saved.get_saved.return_value = [_saved_day([
            {**_block("2026-10-21T09:00:00+01:00", "2026-10-21T10:00:00+01:00", kind="work", ref_id=None), "missed": True},
            {**_block("2026-10-21T14:00:00+01:00", "2026-10-21T16:00:00+01:00"), "missed": True},
            _block("2026-10-21T17:00:00+01:00", "2026-10-21T17:30:00+01:00", kind="work", ref_id=None),
        ])]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert plan["work"]["committed_minutes"] == 30

    async def test_saved_plan_in_the_day_plan_exposes_the_missed_flag(self, service, parts):
        parts.saved.get_saved.return_value = [_saved_day([
            {**_block("2026-10-21T14:00:00+01:00", "2026-10-21T15:00:00+01:00"), "missed": True, "missed_at": "2026-10-21T21:00:00+01:00"},
            _block("2026-10-21T16:00:00+01:00", "2026-10-21T17:00:00+01:00", kind="break", ref_id=None),
        ])]
        parts.tasks.get_task.return_value = _task(4, tags=[])

        saved = _dump(await service.get_plan(date(2026, 10, 21)))["saved_plan"][0]["items"]

        assert saved[0]["missed"] is True and "missed" not in saved[1]

    async def test_time_covered_by_an_event_and_a_task_counts_once(self, service, parts):
        parts.events.get_events.return_value = [
            _event(1, "Workshop", datetime(2026, 10, 21, 14, 0), datetime(2026, 10, 21, 15, 0), tags=["work"]),
        ]
        parts.tasks.get_task.return_value = _task(4, tags=["work"])
        parts.saved.get_saved.return_value = [_saved_day([_block("2026-10-21T14:30:00+01:00", "2026-10-21T16:00:00+01:00")])]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert plan["work"]["committed_minutes"] == 120

    async def test_tasks_without_the_work_tag_and_other_block_kinds_are_ignored(self, service, parts):
        parts.tasks.get_task.return_value = _task(4, tags=["home"])
        parts.saved.get_saved.return_value = [_saved_day([
            _block("2026-10-21T14:00:00+01:00", "2026-10-21T15:00:00+01:00"),
            _block("2026-10-21T16:00:00+01:00", "2026-10-21T17:00:00+01:00", kind="break", ref_id=None),
        ])]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert plan["work"]["committed_minutes"] == 0
        parts.tasks.get_task.assert_awaited_once_with(4)

    async def test_blocks_count_on_their_own_day_only(self, service, parts):
        parts.tasks.get_task.return_value = _task(4, tags=["work"])
        parts.saved.get_saved.return_value = [_saved_day([_block("2026-10-21T09:00:00+01:00", "2026-10-21T10:00:00+01:00")])]

        plan = _dump(await service.get_plan(date(2026, 10, 20), days=2))

        assert [d["work"]["committed_minutes"] for d in plan["days"]] == [0, 60]


@freeze_time("2026-10-21 08:00:00")
class TestActivitySuggestionsSection:
    async def test_suggestions_are_passed_through_without_a_cap(self, service, parts):
        from app.features.organizer.activities.schemas import ActivitySuggestion

        parts.activities.get_suggestions.return_value = [
            ActivitySuggestion(id=5, title="Listen to a podcast", min_minutes=20, max_minutes=60, context="anywhere",
                               tags=["listen"], days_since_last_done=9),
            ActivitySuggestion(id=2, title="Gym", context="out", days_since_last_done=3, target_per_week=3, done_this_week=1),
        ] + [ActivitySuggestion(id=100 + i, title=f"Extra {i}") for i in range(40)]

        plan = _dump(await service.get_plan(date(2026, 10, 21)))

        assert len(plan["activity_suggestions"]) == 42
        assert plan["activity_suggestions"][0] == {
            "id": 5, "title": "Listen to a podcast", "min_minutes": 20, "max_minutes": 60, "context": "anywhere",
            "tags": ["listen"], "days_since_last_done": 9,
        }
        assert plan["activity_suggestions"][1]["done_this_week"] == 1

    async def test_section_omitted_without_activities(self, service):
        assert "activity_suggestions" not in _dump(await service.get_plan(date(2026, 10, 21)))


def _holiday(name, day, country="PT") -> HolidayItem:
    return HolidayItem(name=name, local_name=name, country=country, days_until=0, date=day)


@freeze_time("2026-12-20 10:00:00")
class TestHolidays:
    async def test_holidays_are_listed_on_their_day(self, service, parts):
        parts.holidays.get_holidays.return_value = [_holiday("Natal", date(2026, 12, 25))]
        plan = _dump(await service.get_plan(date(2026, 12, 21), days=7))
        by_date = {d["date"]: d for d in plan["days"]}
        assert by_date["2026-12-25"]["holidays"] == ["Natal (PT)"]
        assert "holidays" not in by_date["2026-12-24"]
        parts.holidays.get_holidays.assert_awaited_once_with(date(2026, 12, 21), date(2026, 12, 27))

    async def test_same_name_in_two_countries_is_one_line(self, service, parts):
        parts.holidays.get_holidays.return_value = [
            _holiday("Christmas Day", date(2026, 12, 25), "PT"), _holiday("Christmas Day", date(2026, 12, 25), "BR"),
            _holiday("Christmas Day", date(2026, 12, 25), "BR"),
        ]
        plan = _dump(await service.get_plan(date(2026, 12, 25)))
        assert plan["holidays"] == ["Christmas Day (PT, BR)"]

    async def test_single_day_without_holidays_omits_the_field(self, service):
        assert "holidays" not in _dump(await service.get_plan(date(2026, 12, 22)))

    async def test_provider_failure_becomes_a_warning(self, service, parts):
        parts.holidays.get_holidays.side_effect = RuntimeError("calendar down")
        plan = _dump(await service.get_plan(date(2026, 12, 22)))
        assert "holidays" not in plan
        assert any("holidays could not be loaded" in w for w in plan["warnings"])

    async def test_no_provider_means_no_holidays(self, parts):
        service = DayPlanService(
            event_service=parts.events, routine_service=parts.routines, task_service=parts.tasks,
            study_service=parts.study, study_today_service=parts.study_today, language_service=parts.language, shopping_service=parts.shopping,
            settings_service=parts.settings, saved_plan_service=parts.saved, activity_service=parts.activities,
            trip_service=parts.trips, holiday_provider=None, travel_time_service=parts.travel_times, time_off_service=TimeOffService(AsyncMock()),
        )
        plan = _dump(await service.get_plan(date(2026, 12, 25)))
        assert "holidays" not in plan and plan["warnings"] == []


def _trip_detail(**kw):
    defaults = dict(
        id=7, name="Christmas", start_date=date(2026, 12, 17), end_date=date(2026, 12, 29),
        leave_home_at=datetime(2026, 12, 17, 7, 30, tzinfo=timezone.utc), timeline=[], visits=[],
    )
    defaults.update(kw)
    return SimpleNamespace(**defaults)


def _leg_row(title, local):
    return SimpleNamespace(kind="leg", title=title, local=local)


@freeze_time("2026-12-14 10:00:00")
class TestTrips:
    async def test_trip_days_carry_day_number_agenda_and_leave_home(self, service, parts):
        parts.trips.get_trips.return_value = [SimpleNamespace(id=7)]
        parts.trips.get_trip_detail.return_value = _trip_detail(
            timeline=[_leg_row("Flight LIS → FCO", datetime(2026, 12, 17, 10, 5))],
        )
        plan = _dump(await service.get_plan(date(2026, 12, 14), days=7))
        by_date = {d["date"]: d for d in plan["days"]}

        assert "trips" not in by_date["2026-12-16"]
        assert by_date["2026-12-17"]["trips"] == [{
            "trip_id": 7, "name": "Christmas", "day": 1, "days": 13,
            "agenda": ["10:05 Flight LIS → FCO"], "leave_home_at": "2026-12-17T07:30:00+00:00",
        }]
        assert by_date["2026-12-18"]["trips"] == [
            {"trip_id": 7, "name": "Christmas", "day": 2, "days": 13, "agenda": []},
        ]
        parts.trips.get_trip_detail.assert_awaited_once_with(7, include_all_visits=True)

    async def test_trips_are_looked_up_for_the_whole_range_in_any_status(self, service, parts):
        await service.get_plan(date(2026, 12, 14), days=3)
        filters = parts.trips.get_trips.call_args.args[0]
        assert (filters.status, filters.date_from, filters.date_to) == ("all", date(2026, 12, 14), date(2026, 12, 16))

    async def test_leave_home_is_compared_on_the_local_date(self, service, parts):
        # 23:30 UTC on 1 July is 00:30 on 2 July in Lisbon (summer time): it belongs to the 2nd.
        parts.trips.get_trips.return_value = [SimpleNamespace(id=7)]
        parts.trips.get_trip_detail.return_value = _trip_detail(
            start_date=date(2027, 7, 1), end_date=date(2027, 7, 5),
            leave_home_at=datetime(2027, 7, 1, 23, 30, tzinfo=timezone.utc),
        )
        plan = _dump(await service.get_plan(date(2027, 7, 1), days=2))
        first, second = plan["days"]
        assert "leave_home_at" not in first["trips"][0]
        assert second["trips"][0]["leave_home_at"] == "2027-07-02T00:30:00+01:00"

    async def test_single_day_puts_the_trip_at_the_top_level(self, service, parts):
        parts.trips.get_trips.return_value = [SimpleNamespace(id=7)]
        parts.trips.get_trip_detail.return_value = _trip_detail()
        plan = _dump(await service.get_plan(date(2026, 12, 20)))
        assert plan["trips"][0]["day"] == 4

    async def test_a_trip_that_vanished_is_skipped(self, service, parts):
        parts.trips.get_trips.return_value = [SimpleNamespace(id=7)]
        parts.trips.get_trip_detail.return_value = None
        assert "trips" not in _dump(await service.get_plan(date(2026, 12, 20)))


@freeze_time("2026-10-21 08:00:00")
class TestTravel:
    async def test_located_events_get_no_travel_and_the_routes_are_the_preferences_map(self, service, parts):
        parts.travel_times.network.return_value = TravelNetwork(
            names={1: "Casa", 2: "Office"}, home_id=1, routes=[(1, 2, "metro", 50), (1, 2, "foot", 56)],
        )
        parts.settings.get.return_value = _settings(travel_times=[
            {"place": "office", "mode": "metro", "minutes": 50}, {"place": "office", "mode": "foot", "minutes": 56},
        ])
        parts.events.get_events.return_value = [
            _event(1, "Office", datetime(2026, 10, 21, 9, 0), datetime(2026, 10, 21, 17, 0), place_id=2),
            _event(1, "Office", datetime(2026, 10, 22, 9, 0), datetime(2026, 10, 22, 17, 0), place_id=2),
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21), days=2))

        assert all(i["kind"] != "travel" for d in plan["days"] for i in d["timeline"])
        event = plan["days"][0]["timeline"][0]
        assert (event["location"], event["place_id"]) == ("Office", 2)
        assert plan["preferences"]["travel_times"] == [  # once per request, however many days
            {"origin": "home", "place": "office", "mode": "metro", "minutes": 50},
            {"origin": "home", "place": "office", "mode": "foot", "minutes": 56},
        ]
        assert plan["warnings"] == []

    async def test_assumed_travel_is_one_warning_line_for_the_whole_plan(self, service, parts):
        parts.events.get_events.return_value = [
            _event(7, "Rehearsal", datetime(2026, 10, 21, 19, 0), datetime(2026, 10, 21, 21, 0)),
            _event(7, "Rehearsal", datetime(2026, 10, 22, 19, 0), datetime(2026, 10, 22, 21, 0)),
            _event(8, "Party", datetime(2026, 10, 22, 22, 0), datetime(2026, 10, 22, 23, 30)),
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21), days=2))

        assert plan["warnings"] == [
            "Assumed 30 min travel each way for in-person events with no location or travel minutes: "
            "Rehearsal (7), Party (8). Ask the user: link a location, set the travel minutes, or mark it remote or free",
        ]

    async def test_missing_route_warnings_are_not_repeated_on_each_day(self, service, parts):
        parts.travel_times.network.return_value = TravelNetwork(names={1: "Casa", 3: "School"}, home_id=1, routes=[])
        parts.events.get_events.return_value = [
            _event(5, "Pickup", datetime(2026, 10, 21, 17, 0), datetime(2026, 10, 21, 17, 30), place_id=3),
            _event(5, "Pickup", datetime(2026, 10, 22, 17, 0), datetime(2026, 10, 22, 17, 30), place_id=3),
        ]

        plan = _dump(await service.get_plan(date(2026, 10, 21), days=2))

        assert plan["warnings"] == [
            "No travel time saved between Casa and School: ask the user and offer to save it"
        ]


class TestStudySession:
    async def test_todays_plan_carries_the_session_with_durations(self, service, parts):
        from app.shared.utils.timezone import local_today

        plan = _dump(await service.get_plan(local_today()))

        session = plan["study"]["session"]
        assert session["minutes"] == 25 and session["review_due"] == ["Guitar"]
        assert [(i["item_id"], i["minutes"], i["track"]) for i in session["items"]] == [
            (5, 15, "Guitar"), (6, 10, "Guitar")]

    async def test_a_plan_for_another_day_has_no_session(self, service, parts):
        plan = _dump(await service.get_plan(date(2031, 1, 6)))

        assert "session" not in plan["study"]
        parts.study_today.get_today.assert_not_awaited()
