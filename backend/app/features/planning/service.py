import logging
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.features.language.sessions.service import SessionService as LanguageSessionService
from app.features.organizer.time_off.rules import TimeOff
from app.features.organizer.time_off.service import TimeOffService
from app.features.organizer.activities.service import ActivityService
from app.features.organizer.calendar_events.schemas import EventFilters, EventRead
from app.features.organizer.calendar_events.service import CalendarEventService
from app.features.organizer.travel_times.service import TravelTimeService
from app.features.organizer.routines.expansion import expand_scheduled_steps, localize, scheduled_dates
from app.features.organizer.routines.schemas import RoutineRead
from app.features.organizer.routines.service import RoutineService
from app.features.organizer.shopping.schemas import ShoppingItemFilters
from app.features.organizer.shopping.service import ShoppingService
from app.features.organizer.tasks.recurrence import is_due_today, is_long_cycle
from app.features.organizer.tasks.schemas import TaskFilters, TaskRead
from app.features.organizer.tasks.service import TaskService
from app.features.travel.briefing import build_agenda
from app.features.travel.trips.schemas import TripFilters
from app.features.travel.trips.service import TripService
from app.features.planning import timeline
from app.features.planning.saved_plans.service import SavedPlanService
from app.features.planning.schemas import (
    DayPlanRead,
    DayRead,
    LanguageProgress,
    OfficeSummary,
    RecurringTaskItem,
    RoutineBlock,
    ShoppingSection,
    StudyItemRef,
    StudySession,
    StudySessionItem,
    StudyPlanSummary,
    StudySection,
    SuggestedRun,
    TaskItem,
    TripDay,
    WorkSummary,
)
from app.features.planning.saved_plans.schemas import SavedDayPlanRead
from app.features.planning.settings_service import PlanningSettingsService
from app.features.study.plans.service import StudyPlanService
from app.features.study.today.service import StudyTodayService
from app.shared.utils.time_text import weekday_key
from app.shared.protocols.holiday import HolidayProvider
from app.shared.utils.timezone import local_now, local_timezone, local_timezone_name, local_today

logger = logging.getLogger(__name__)

MAX_DAYS = 7
_TASK_CAP = 30
_EVENT_LIMIT = 500
_ASSUMED_CONTEXT = "anywhere"
_UNCATEGORISED = "other"
_UTC = timezone.utc


class DayPlanService:
    """Read-only aggregation of Alfred's data for planning a day or a week. It never schedules anything."""

    def __init__(
        self,
        event_service: CalendarEventService,
        routine_service: RoutineService,
        task_service: TaskService,
        study_service: StudyPlanService,
        study_today_service: StudyTodayService,
        language_service: LanguageSessionService,
        shopping_service: ShoppingService,
        settings_service: PlanningSettingsService,
        saved_plan_service: SavedPlanService,
        activity_service: ActivityService,
        trip_service: TripService,
        holiday_provider: HolidayProvider | None,
        travel_time_service: TravelTimeService,
        time_off_service: TimeOffService,
    ) -> None:
        self._events = event_service
        self._routines = routine_service
        self._tasks = task_service
        self._study = study_service
        self._study_today = study_today_service
        self._language = language_service
        self._shopping = shopping_service
        self._settings = settings_service
        self._saved = saved_plan_service
        self._activities = activity_service
        self._trips = trip_service
        self._holidays = holiday_provider
        self._travel_times = travel_time_service
        self._time_off = time_off_service

    async def get_plan(
        self, start: date | None = None, days: int = 1, work_minutes: int | None = None
    ) -> DayPlanRead:
        first = start or local_today()
        dates = [first + timedelta(days=i) for i in range(days)]
        settings = await self._settings.get()
        warnings: list[str] = []

        events = await self._load_events(dates)
        saved = await self._saved.get_saved(dates[0], dates[-1])
        work_task_blocks = await self._work_task_blocks(saved, settings.work_tag)
        routines_by_id, scheduled_routines, note_titles = await self._load_routines(events)
        graph = await self._travel_graph(settings)
        assumed_events: list[tuple[int, str]] = []
        off = await self._time_off.get(dates[0], dates[-1])
        day_reads = [
            self._build_day(
                d, events, routines_by_id, scheduled_routines, note_titles, settings,
                0 if work_minutes is None and d in off.work else work_minutes, warnings,
                work_task_blocks.get(d, []), graph, assumed_events,
            )
            for d in dates
        ]
        if assumed_events:
            warnings.append(_assumed_travel_warning(assumed_events, graph.default_minutes))
        warnings[:] = list(dict.fromkeys(warnings))
        holidays = await self._holidays_by_day(dates, warnings)
        trip_days = await self._trip_days(dates)
        for day in day_reads:
            day.holidays = holidays.get(day.date)
            day.trips = trip_days.get(day.date)
        office = await self._office_summary(first, settings)
        tasks = await self._task_sections(dates, warnings, settings, off)

        plan = DayPlanRead(
            date=first.isoformat(),
            timezone=local_timezone_name(),
            preferences=_preferences(settings),
            office=office,
            overdue_tasks=tasks["overdue"],
            due_tasks=tasks["due"],
            recurring_tasks=tasks["recurring"],
            backlog_tasks=tasks["backlog"],
            study=await self._study_section(settings.study_items_per_plan, first),
            shopping=await self._shopping_section(settings.shopping_run_minutes),
            activity_suggestions=await self._activities.get_suggestions() or None,
            saved_plan=self._saved_plans(saved),
            warnings=warnings,
        )
        if days == 1:
            day = day_reads[0]
            plan.work, plan.timeline, plan.routine_blocks, plan.all_day, plan.holidays, plan.trips = (
                day.work, day.timeline, day.routine_blocks, day.all_day, day.holidays, day.trips,
            )
        else:
            plan.days = day_reads
        logger.debug("Day plan built: first=%s days=%d warnings=%d", first, days, len(warnings))
        return plan

    # --- events, routines, days -------------------------------------------------------------

    async def _load_events(self, dates: list[date]) -> list[EventRead]:
        filters = EventFilters(
            limit=_EVENT_LIMIT,
            start_from=datetime.combine(dates[0], datetime.min.time()),
            start_to=datetime.combine(dates[-1], datetime.max.time().replace(microsecond=0)),
        )
        return await self._events.get_events(filters)

    async def _travel_graph(self, settings: Any) -> timeline.TravelGraph:
        network = await self._travel_times.network()
        return timeline.TravelGraph(
            names=network.names,
            home_id=network.home_id,
            routes=frozenset((origin, destination) for origin, destination, _mode, _minutes in network.routes),
            default_minutes=settings.default_travel_minutes,
        )

    async def _load_routines(
        self, events: list[EventRead]
    ) -> tuple[dict[int, RoutineRead], list[RoutineRead], dict[int, str]]:
        routine_ids = sorted({e.routine_id for e in events if e.routine_id is not None})
        attached = await self._routines.get_routines_by_ids(routine_ids)
        scheduled = await self._routines.get_active_scheduled_routines()
        note_ids = sorted({
            step.checklist_note_id for routine in (*attached, *scheduled) for step in routine.steps
            if step.checklist_note_id is not None
        })
        note_titles = await self._routines.get_note_titles(note_ids) if note_ids else {}
        return {r.id: r for r in attached}, scheduled, note_titles

    def _build_day(
        self,
        day: date,
        events: list[EventRead],
        routines_by_id: dict[int, RoutineRead],
        scheduled_routines: list[RoutineRead],
        note_titles: dict[int, str],
        settings: Any,
        work_minutes: int | None,
        warnings: list[str],
        work_task_blocks: list[tuple[datetime, datetime]],
        graph: timeline.TravelGraph,
        assumed_events: list[tuple[int, str]],
    ) -> DayRead:
        day_timeline = timeline.build_timeline(
            events, routines_by_id, note_titles, day, settings.office_tag, graph, settings.work_tag
        )
        items = day_timeline.items
        warnings.extend(day_timeline.warnings)
        assumed_events.extend(day_timeline.assumed_events)
        blocks: list[RoutineBlock] = []
        for routine in scheduled_routines:
            try:
                runs_today = day in scheduled_dates(routine.recurrence_rule, routine.starts_on, day, day)
            except ValueError as exc:
                warnings.append(f"Routine {routine.id} ({routine.name}) has an invalid recurrence rule: {exc}")
                continue
            if runs_today:
                windows = expand_scheduled_steps(routine.steps, [day])
                blocks.extend(timeline.routine_blocks_for(routine.name, windows, note_titles))
        if work_minutes is not None:
            target = work_minutes
        elif weekday_key(day) in settings.workdays:
            target = settings.work_target_minutes
        else:
            target = 0
        committed = timeline.committed_work_minutes(events, day, settings.work_tag, work_task_blocks)
        return DayRead(
            date=day.isoformat(),
            timeline=items,
            routine_blocks=blocks,
            all_day=timeline.all_day_for_day(events, day),
            work=WorkSummary(
                target_minutes=target,
                committed_minutes=committed,
                remaining_minutes=max(0, target - committed),
                preferred_windows=settings.preferred_work_windows or None,
            ),
        )

    async def _holidays_by_day(self, dates: list[date], warnings: list[str]) -> dict[str, list[str]]:
        """Public holidays per ISO date, one line per name with every country that has it."""
        if self._holidays is None:
            return {}
        try:
            # No session: the plan is a read-only request that never commits, so the provider call is not logged.
            found = await self._holidays.get_holidays(dates[0], dates[-1])
        except Exception:
            logger.warning("Failed to fetch holidays for the day plan", exc_info=True)
            warnings.append("Public holidays could not be loaded; check the calendar for holidays this week")
            return {}
        countries: dict[str, dict[str, list[str]]] = {}
        for holiday in found:
            names = countries.setdefault(holiday.date.isoformat(), {})
            codes = names.setdefault(holiday.name, [])
            if holiday.country not in codes:
                codes.append(holiday.country)
        return {
            day: [f"{name} ({', '.join(codes)})" for name, codes in names.items()]
            for day, names in countries.items()
        }

    async def _trip_days(self, dates: list[date]) -> dict[str, list[TripDay]]:
        """For each plan date inside a trip: which day of the trip it is, its agenda and the leave-home time."""
        trips = await self._trips.get_trips(TripFilters(status="all", date_from=dates[0], date_to=dates[-1]))
        result: dict[str, list[TripDay]] = {}
        for listed in trips:
            trip = await self._trips.get_trip_detail(listed.id, include_all_visits=True)
            if trip is None:
                continue
            leave = trip.leave_home_at.astimezone(local_timezone()) if trip.leave_home_at else None
            for day in dates:
                if not trip.start_date <= day <= trip.end_date:
                    continue
                result.setdefault(day.isoformat(), []).append(TripDay(
                    trip_id=trip.id,
                    name=trip.name,
                    day=(day - trip.start_date).days + 1,
                    days=(trip.end_date - trip.start_date).days + 1,
                    agenda=build_agenda(trip, day),
                    leave_home_at=timeline.iso_local(leave) if leave and leave.date() == day else None,
                ))
        return result

    async def _office_summary(self, first: date, settings: Any) -> OfficeSummary | None:
        if settings.office_days_per_week is None:
            return None
        monday, sunday = timeline.week_bounds(first)
        events = await self._events.get_events(
            EventFilters(
                limit=_EVENT_LIMIT,
                tags=[settings.office_tag],
                start_from=datetime.combine(monday, datetime.min.time()),
                start_to=datetime.combine(sunday, datetime.max.time().replace(microsecond=0)),
            )
        )
        min_minutes = settings.office_min_minutes or 0
        planned = timeline.office_days(events, settings.office_tag, min_minutes)
        return OfficeSummary(
            goal_per_week=settings.office_days_per_week,
            min_minutes=min_minutes,
            planned_this_week=len(planned),
            days_left_in_week=timeline.days_left_in_week(first),
        )

    # --- tasks -----------------------------------------------------------------------------

    async def _task_sections(
        self, dates: list[date], warnings: list[str], settings: Any, off: TimeOff
    ) -> dict[str, list]:
        tasks = await self._tasks.get_tasks(TaskFilters(status="ACTIVE", limit=_EVENT_LIMIT))
        range_start, _ = timeline.day_bounds(dates[0])
        _, range_end = timeline.day_bounds(dates[-1])
        boundary = max(local_now().astimezone(_UTC), range_start.astimezone(_UTC))
        lookahead_end = (range_end + timedelta(days=settings.due_lookahead_days)).astimezone(_UTC)
        range_end_utc = range_end.astimezone(_UTC)
        today = local_today()

        overdue: list[tuple[datetime, TaskRead]] = []
        due: list[tuple[datetime, TaskRead]] = []
        backlog: list[TaskRead] = []
        recurring: list[RecurringTaskItem] = []

        for task in tasks:
            available = localize(task.available_from).astimezone(_UTC) if task.available_from else None
            if available is not None and available >= range_end_utc:
                continue  # cannot be placed yet; it shows up in a later plan
            working_days = [d for d in dates if not off.reason_for(task.tags, d)]
            if not working_days:
                continue  # time off on every day of the plan
            if task.recurrence_rule:
                item = _recurring_item(task, working_days, today)
                if item is not None:
                    recurring.append(item)
                continue
            if task.deadline is None:
                backlog.append(task)
                continue
            deadline = localize(task.deadline).astimezone(_UTC)
            if deadline < boundary:
                overdue.append((deadline, task))
            elif deadline < lookahead_end:
                due.append((deadline, task))

        overdue_items = [_task_item(t) for _, t in sorted(overdue, key=lambda pair: pair[0])[:_TASK_CAP]]
        due_items = [_task_item(t) for _, t in sorted(due, key=lambda pair: pair[0])[:_TASK_CAP]]
        backlog_items = [_task_item(t) for t in backlog[:_TASK_CAP]]
        recurring = recurring[:_TASK_CAP]
        warnings.extend(_assumption_warnings(
            [*overdue_items, *due_items, *recurring, *backlog_items], settings.assumed_estimate_minutes
        ))
        warnings.extend(_backlog_warnings(backlog, settings.backlog_stale_days))
        return {"overdue": overdue_items, "due": due_items, "recurring": recurring, "backlog": backlog_items}

    # --- study, language, shopping ---------------------------------------------------------

    async def _study_section(self, items_per_plan: int, first: date) -> StudySection:
        session = None
        if first == local_today():
            today = await self._study_today.get_today(first)
            session = StudySession(
                mode=today.mode, reason=today.reason, minutes=today.minutes, review_due=today.review_due,
                items=[
                    StudySessionItem(
                        item_id=i.item_id, description=i.description, minutes=i.minutes, track=i.track_name,
                        kind=i.kind,
                    )
                    for i in today.items
                ],
            )
        overview = await self._study.get_overview()
        plans = []
        for plan in overview.active:
            open_items = [StudyItemRef(item_id=i.id, description=i.description) for i in plan.items if not i.done]
            if not open_items:
                continue
            plans.append(
                StudyPlanSummary(
                    plan_id=plan.id, title=plan.title, goal=plan.goal, priority=plan.priority,
                    tags=plan.tags or None, open_items=open_items[:items_per_plan],
                )
            )
        progress = await self._language.get_daily_progress()
        language = [
            LanguageProgress(
                track=p.track_code, daily_quota=p.daily_quota, done_today=p.completed_today, quota_met=p.quota_met
            )
            for p in progress
        ]
        return StudySection(session=session, plans=plans, language=language)

    async def _work_task_blocks(
        self, saved: list[SavedDayPlanRead], work_tag: str
    ) -> dict[date, list[tuple[datetime, datetime]]]:
        """Saved blocks that count as work, by plan date: `work` blocks and blocks of tasks carrying the work tag.

        Blocks the user marked as missed are left out: that time was not worked.
        """
        wanted = work_tag.lower()
        is_work: dict[int, bool] = {}
        blocks: dict[date, list[tuple[datetime, datetime]]] = {}
        for plan in saved:
            for item in plan.items:
                if item.missed:
                    continue
                if item.kind == "work":
                    blocks.setdefault(plan.plan_date, []).append(
                        (datetime.fromisoformat(item.start), datetime.fromisoformat(item.end))
                    )
                    continue
                if item.kind != "task" or item.ref_id is None:
                    continue
                if item.ref_id not in is_work:
                    task = await self._tasks.get_task(item.ref_id)
                    is_work[item.ref_id] = task is not None and wanted in {t.lower() for t in task.tags or []}
                if is_work[item.ref_id]:
                    blocks.setdefault(plan.plan_date, []).append(
                        (datetime.fromisoformat(item.start), datetime.fromisoformat(item.end))
                    )
        return blocks

    def _saved_plans(self, plans: list[SavedDayPlanRead]) -> list[dict[str, Any]] | None:
        if not plans:
            return None
        hidden = {"id", "source", "created_at", "updated_at", "archived_at"}
        return [p.model_dump(mode="json", exclude=hidden, exclude_none=True) for p in plans]

    async def _shopping_section(self, run_minutes: int) -> ShoppingSection | None:
        pending = await self._shopping.list_items(ShoppingItemFilters(status="pending", limit=500))
        due_recurring = await self._shopping.list_due_recurrences()
        if not pending and not due_recurring:
            return None
        names = await self._shopping.category_names() if pending else {}
        return ShoppingSection(
            pending_items=len(pending),
            due_recurring=len(due_recurring),
            suggested_run=SuggestedRun(estimate_minutes=run_minutes, context="out"),
            by_category=_count_by([names.get(item.category_id, _UNCATEGORISED) for item in pending]),
        )


def _count_by(keys: list[str]) -> dict[str, int]:
    """Counts per key, largest first: enough for the planner to tell a pharmacy stop from a supermarket run."""
    return dict(Counter(keys).most_common())


def _preferences(settings: Any) -> dict[str, Any]:
    prefs = {
        "wake_time": settings.wake_time,
        "sleep_time": settings.sleep_time,
        "work_target_minutes": settings.work_target_minutes,
        "preferred_work_windows": settings.preferred_work_windows or None,
        "conventions": settings.conventions,
        "travel_times": [t.model_dump() for t in settings.travel_times] or None,
        "default_travel_minutes": settings.default_travel_minutes,
        "walk_tolerance_minutes": settings.walk_tolerance_minutes,
    }
    return {k: v for k, v in prefs.items() if v is not None}


def _assumed_travel_warning(events: list[tuple[int, str]], minutes: int) -> str:
    """One line for every in-person event whose travel was assumed (each occurrence of a series counts once)."""
    unique = list(dict.fromkeys(events))
    listed = ", ".join(f"{title} ({event_id})" for event_id, title in unique[:_MAX_LISTED_IDS])
    more = f" and {len(unique) - _MAX_LISTED_IDS} more" if len(unique) > _MAX_LISTED_IDS else ""
    return (
        f"Assumed {minutes} min travel each way for in-person events with no location or travel minutes: "
        f"{listed}{more}. Ask the user: link a location, set the travel minutes, or mark it remote or free"
    )


def _task_item(task: TaskRead) -> TaskItem:
    return TaskItem(**_task_fields(task))


def _task_fields(task: TaskRead) -> dict[str, Any]:
    return {
        "id": task.id,
        "title": task.title,
        "estimate_minutes": task.estimate_minutes,
        "context": task.context,
        "tags": task.tags or None,
        "priority": task.priority,
        "urgency": task.urgency,
        "deadline": timeline.iso_local(localize(task.deadline)) if task.deadline else None,
        "available_from": timeline.iso_local(localize(task.available_from)) if task.available_from else None,
        "created_at": timeline.iso_local(localize(task.created_at)) if task.created_at else None,
    }


def _recurring_item(task: TaskRead, dates: list[date], today: date) -> RecurringTaskItem | None:
    rule = task.recurrence_rule
    if is_long_cycle(rule):
        # Yearly / every-N-months: offered while its window before the deadline is open and not done.
        if task.is_done_in_cycle or not is_due_today(rule, today, task.deadline, task.available_from):
            return None
        return RecurringTaskItem(**_task_fields(task), flexible=True)
    done_now = task.is_done_in_cycle and today in dates
    if timeline.is_flexible_cadence(rule):
        if done_now:
            return None
        return RecurringTaskItem(**_task_fields(task), flexible=True)
    due_dates = [d for d in timeline.recurring_due_dates(rule, dates) if not (done_now and d == today)]
    if not due_dates:
        return None
    return RecurringTaskItem(**_task_fields(task), due_dates=[d.isoformat() for d in due_dates])


_MAX_LISTED_IDS = 5


def _assumption_warnings(items: list[TaskItem], assumed_minutes: int) -> list[str]:
    missing_estimate = [t.id for t in items if t.estimate_minutes is None]
    missing_context = [t.id for t in items if t.context is None]
    both = sorted(set(missing_estimate) & set(missing_context))
    only_estimate = sorted(set(missing_estimate) - set(both))
    only_context = sorted(set(missing_context) - set(both))
    assumed = f"assumed {assumed_minutes} min / {_ASSUMED_CONTEXT}"
    warnings = []
    if both:
        warnings.append(f"{_ids(both)} no estimate and no context; {assumed}.")
    if only_estimate:
        warnings.append(f"{_ids(only_estimate)} no estimate; assumed {assumed_minutes} min.")
    if only_context:
        warnings.append(f"{_ids(only_context)} no context; assumed {_ASSUMED_CONTEXT}.")
    return warnings


def _backlog_warnings(backlog: list[TaskRead], stale_days: int) -> list[str]:
    """A backlog cut at the cap, and tasks sitting in it past `stale_days`, counted over the whole backlog."""
    warnings = []
    if len(backlog) > _TASK_CAP:
        warnings.append(f"Backlog: showing {_TASK_CAP} of {len(backlog)} tasks (by urgency, priority, newest first).")
    now = local_now()
    cutoff = now - timedelta(days=stale_days)
    stale = sorted((t for t in backlog if localize(t.created_at) < cutoff), key=lambda t: localize(t.created_at))
    if stale:
        oldest = stale[0]
        age = (now - localize(oldest.created_at)).days
        warnings.append(
            f"{_ids([t.id for t in stale])} been in the backlog over {stale_days} days "
            f"(oldest: task {oldest.id}, {age} days): plan it, give it a deadline or cancel it."
        )
    return warnings


def _ids(ids: list[int]) -> str:
    """Names the tasks, or only counts them past `_MAX_LISTED_IDS` so a big backlog is one short line."""
    if len(ids) > _MAX_LISTED_IDS:
        return f"{len(ids)} tasks have"
    label = "Task" if len(ids) == 1 else "Tasks"
    verb = "has" if len(ids) == 1 else "have"
    return f"{label} {', '.join(str(i) for i in ids)} {verb}"
