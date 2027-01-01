import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings

from app.features.core.overload.schemas import OverloadSnapshot
from app.features.core.overload.service import OverloadService
from app.features.core.reminders import escalation
from app.features.organizer.time_off.service import TimeOffService
from app.features.core.reminders.schemas import ReminderDigest, ReminderSettingsRead, StudyReminderItem
from app.features.core.reminders.settings_service import ReminderSettingsService
from app.features.core.working_memory.keys import REMINDER_MARKER, TASK_SNOOZE_MARKER
from app.features.core.working_memory.repository import WorkingMemoryRepository
from app.features.core.working_memory.schemas import WorkingMemoryCreate, WorkingMemoryFilters
from app.features.core.working_memory.service import WorkingMemoryService
from app.features.organizer.calendar_events.schemas import EventFilters
from app.features.organizer.calendar_events.service import CalendarEventService
from app.features.organizer.shopping.repository import ShoppingRepository
from app.features.organizer.shopping.schemas import ShoppingItemFilters
from app.features.organizer.tasks.recurrence import is_due_today
from app.features.organizer.tasks.schemas import TaskFilters, TaskUpdate
from app.features.organizer.tasks.service import TaskService
from app.features.study.today.service import StudyTodayService
from app.features.travel.reminders import TravelReminderService
from app.features.culture.reminders import CultureReminderService
from app.shared.utils.timezone import local_now

logger = logging.getLogger(__name__)

_PRIORITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


@dataclass
class _TaskReminder:
    task: Any  # TaskRead; typed Any to avoid a schemas import cycle risk
    urgency: str
    is_overdue: bool = False


def _task_sort_key(entry: _TaskReminder) -> tuple:
    return (
        _PRIORITY_ORDER.get(entry.task.priority, len(_PRIORITY_ORDER)),
        0 if entry.is_overdue else 1,
        entry.task.deadline or datetime.max,
    )


def _format_task_line(entry: _TaskReminder, today: date) -> str:
    details = [entry.task.priority]
    deadline = entry.task.deadline
    if entry.is_overdue:
        details.append("overdue")
    elif deadline is not None:
        prefix = "due" if deadline.date() == today else "due tomorrow"
        details.append(f"{prefix} {deadline.strftime('%H:%M')}")
    return f"- {entry.task.title} ({', '.join(details)})"


def _select_entries(
    entries: list[_TaskReminder], max_listed: int | None
) -> tuple[list[_TaskReminder], list[_TaskReminder]]:
    """Urgent tasks first, then by priority; `max_listed` caps the digest (None = no cap)."""
    ordered = sorted(
        entries, key=lambda e: (0 if e.urgency == "URGENT" else 1, _task_sort_key(e))
    )
    if max_listed is None:
        return ordered, []
    return ordered[:max_listed], ordered[max_listed:]


def _format_task_lines(
    shown: list[_TaskReminder], omitted: list[_TaskReminder], summary_lines: list[str], today: date
) -> list[str]:
    urgent = [e for e in shown if e.urgency == "URGENT"]
    normal = [e for e in shown if e.urgency != "URGENT"]
    lines: list[str] = []
    if urgent:
        lines.append("Urgent tasks:")
        lines.extend(_format_task_line(entry, today) for entry in urgent)
    if normal:
        if lines:
            lines.append("")
        lines.append("Normal tasks:")
        lines.extend(_format_task_line(entry, today) for entry in normal)
    if omitted:
        lines.append(f"+{len(omitted)} more task(s) not shown, see the portal")
    lines.extend(summary_lines)
    return lines


def _overload_header(snapshot: OverloadSnapshot) -> str:
    return (
        f"⚠️ Overloaded: {snapshot.overdue} overdue, {snapshot.urgent} urgent. "
        "Showing the top tasks only; open the portal to catch up."
    )


def undated_escalation_snooze_key(task_id: int) -> str:
    return f"{TASK_SNOOZE_MARKER}:{task_id}"


async def snooze_undated_escalation(
    working_memory_service: WorkingMemoryService,
    task_id: int,
    days: int,
    task_service: TaskService | None = None,
    current_urgency: str | None = None,
) -> datetime:
    """Shared by the Telegram `task.snooze` command and the portal's snooze button.

    Snoozing means "I've seen this, stop bugging me" -- so if the task was already
    flagged URGENT, clear that too (not just the future reminder), matching what
    completing or rescheduling the task already does. Callers without a number of days
    use the `reminders.undated_task_snooze_days` setting.
    """
    key = undated_escalation_snooze_key(task_id)
    expires_at = datetime.now(timezone.utc) + timedelta(days=days)
    await working_memory_service.upsert(WorkingMemoryCreate(key=key, value="snoozed", expires_at=expires_at))
    logger.info("Task escalation snoozed: id=%d days=%d until=%s", task_id, days, expires_at.isoformat())
    if task_service is not None and current_urgency == "URGENT":
        await task_service.update_task(task_id, TaskUpdate(urgency="NORMAL"))
        logger.info("Task urgency reset on snooze: id=%d", task_id)
    return expires_at


def _session_link() -> str:
    """The portal's practice page (scores, metronome), when the portal's public address is configured."""
    base = get_settings().portal_url
    return f"\n{base}/study/session" if base else ""


class ReminderService:
    def __init__(
        self, session: AsyncSession, task_service: TaskService, culture: CultureReminderService | None = None
    ) -> None:
        self._culture_reminder_service = culture
        self._session = session
        self._task_service = task_service
        self._event_service = CalendarEventService(provider=None, session=session)
        self._shopping_repo = ShoppingRepository(session)
        self._time_off = TimeOffService(session)
        self._working_memory_repo = WorkingMemoryRepository(session)
        self._travel_reminder_service = TravelReminderService(session)
        self._settings_service = ReminderSettingsService(session)
        self._overload_service = OverloadService(session, task_service)
        # The reminders route already stays silent during a global pause, so no pause service is needed here.
        self._study_today_service = StudyTodayService(session, self._event_service, self._overload_service, None)

    async def build_due_digest(self) -> ReminderDigest:
        now = local_now().replace(tzinfo=None)
        today = now.date()
        settings = await self._settings_service.get()
        previous_level = await self._overload_service.previous_level()

        entries, summary_lines = await self._collect_task_entries(now, today, settings)
        # Measured after escalation, so tasks escalated in this very run count as urgent.
        snapshot = await self._overload_service.snapshot()
        overloaded = snapshot.level == "overloaded"

        shown, omitted = _select_entries(entries, settings.overload_max_listed if overloaded else None)
        for entry in shown:
            ttl = escalation.task_dedup_ttl(entry.urgency, entry.task.priority, overloaded, settings)
            await self._mark_reminded("task", entry.task.id, today, ttl)

        lines: list[str] = []
        if previous_level == "overloaded" and snapshot.level == "ok":
            lines.append("✅ Backlog cleared, you're no longer overloaded.")
        lines.extend(_format_task_lines(shown, omitted, summary_lines, today))
        lines.extend(await self._collect_event_lines(now, today, settings.event_lookahead_hours))
        lines.extend(await self._collect_shopping_lines(today))
        study_lines, study_items = await self._collect_study_lines(today)
        lines.extend(study_lines)
        lines.extend(await self._collect_travel_lines(today))
        lines.extend(await self._collect_culture_lines(today))

        await self._overload_service.record_run(snapshot, listed=len(shown), omitted=len(omitted))

        if not lines:
            return ReminderDigest(date=today, has_content=False, text="")
        header = ["⏰ Reminders"]
        if overloaded:
            header.append(_overload_header(snapshot))
        return ReminderDigest(
            date=today, has_content=True, text="\n".join([*header, *lines]), study_items=study_items
        )

    async def _collect_task_entries(
        self, now: datetime, today, settings: ReminderSettingsRead
    ) -> tuple[list[_TaskReminder], list[str]]:
        entries = await self._collect_dated_task_entries(now, today, settings)
        undated_entries, summary_lines = await self._collect_undated_task_entries(today, settings)
        entries.extend(undated_entries)
        return entries, summary_lines

    async def _collect_dated_task_entries(
        self, now: datetime, today, settings: ReminderSettingsRead
    ) -> list[_TaskReminder]:
        lookahead = timedelta(hours=settings.task_lookahead_hours)
        tasks = await self._task_service.get_tasks(
            TaskFilters(status="ACTIVE", deadline_to=now + lookahead, limit=100)
        )
        off = await self._time_off.get(today, today)
        entries: list[_TaskReminder] = []
        for task in tasks:
            if off.reason_for(task.tags, today):
                continue  # on time off: no reminder and no escalation
            if task.deadline is None:
                continue
            if task.recurrence_rule is not None and (
                not is_due_today(task.recurrence_rule, today, task.deadline, task.available_from)
                or task.is_done_in_cycle
            ):
                continue
            is_overdue = task.deadline < now
            if not is_overdue and task.deadline > now + lookahead:
                continue

            urgency = task.urgency
            if (
                is_overdue
                and urgency == "NORMAL"
                and now - task.deadline >= escalation.overdue_grace(task.priority, settings)
            ):
                await self._task_service.update_task(task.id, TaskUpdate(urgency="URGENT"))
                logger.info(
                    "Task urgency escalated: id=%d title=%r deadline=%s",
                    task.id, task.title, task.deadline,
                )
                urgency = "URGENT"

            if await self._already_reminded("task", task.id, today):
                continue

            entries.append(_TaskReminder(task=task, urgency=urgency, is_overdue=is_overdue))
        return entries

    async def _collect_undated_task_entries(
        self, today, settings: ReminderSettingsRead
    ) -> tuple[list[_TaskReminder], list[str]]:
        tasks = await self._task_service.get_tasks(TaskFilters(status="ACTIVE", limit=100))
        off = await self._time_off.get(today, today)
        undated = [task for task in tasks if task.deadline is None and not off.reason_for(task.tags, today)]

        now = local_now()
        escalated = []
        quiet = []
        for task in undated:
            if task.recurrence_rule is not None and (
                not is_due_today(task.recurrence_rule, today) or task.is_done_in_cycle
            ):
                continue
            if await self._is_escalation_snoozed(task.id):
                quiet.append(task)
                continue

            # Recurring tasks are exempt: each cycle starts fresh, so created_at age
            # says nothing about whether the current occurrence is neglected.
            if (
                task.urgency == "NORMAL"
                and task.recurrence_rule is None
                and escalation.is_stale_undated(task.created_at, now, task.priority, settings)
            ):
                task = await self._task_service.update_task(task.id, TaskUpdate(urgency="URGENT"))
                logger.info(
                    "Task urgency escalated: id=%d title=%r reason=no_deadline_stale created_at=%s",
                    task.id, task.title, task.created_at,
                )
            if task.urgency == "URGENT" or task.priority == "HIGH":
                escalated.append(task)
            else:
                quiet.append(task)

        entries: list[_TaskReminder] = []
        for task in escalated:
            if await self._already_reminded("task", task.id, today):
                continue
            entries.append(_TaskReminder(task=task, urgency=task.urgency))

        summary_lines: list[str] = []
        if quiet and not await self._already_reminded("task_undated_summary", 0, today):
            summary_lines.append(f"{len(quiet)} other task(s) without a due date")
            await self._mark_reminded("task_undated_summary", 0, today, escalation.DAILY_DEDUP_TTL)

        return entries, summary_lines

    async def _collect_event_lines(self, now: datetime, today, lookahead_hours: int) -> list[str]:
        events = await self._event_service.get_events(
            EventFilters(start_from=now, start_to=now + timedelta(hours=lookahead_hours), limit=50)
        )
        lines: list[str] = []
        for event in events:
            # The range also returns one-off events already running, which are not "starting soon".
            if not event.recurrence_rule and event.start_datetime < now:
                continue
            if await self._already_reminded("event", event.id, today):
                continue
            start_time = "All day" if event.all_day else event.start_datetime.strftime("%H:%M")
            lines.append(f"Starting soon ({start_time}): {event.title}")
            await self._mark_reminded("event", event.id, today, escalation.DAILY_DEDUP_TTL)
        return lines

    async def _collect_shopping_lines(self, today) -> list[str]:
        items = await self._shopping_repo.list(ShoppingItemFilters(status="pending", limit=100))
        if not items:
            return []
        if await self._already_reminded("shopping", 0, today):
            return []
        await self._mark_reminded("shopping", 0, today, escalation.DAILY_DEDUP_TTL)
        return [f"Shopping list still has {len(items)} pending item(s)"]

    async def _collect_study_lines(self, today) -> tuple[list[str], list[StudyReminderItem]]:
        """Today's practice session, once a day. Missed practice never repeats or escalates: it just stays due."""
        session = await self._study_today_service.get_today(today)
        lines = []
        if session.items and not await self._already_reminded("study_plans", 0, today):
            await self._mark_reminded("study_plans", 0, today, escalation.DAILY_DEDUP_TTL)
            lines.append(f"🎯 Practice today (~{session.minutes} min), tap an item when you've done it{_session_link()}")
            items = [
                StudyReminderItem(item_id=i.item_id, description=i.description, minutes=i.minutes, track=i.track_name)
                for i in session.items
            ]
        else:
            items = []
        if session.review_due and not await self._already_reminded("study_review", 0, today):
            await self._mark_reminded("study_review", 0, today, escalation.DAILY_DEDUP_TTL)
            lines.append("📝 Review due: " + ", ".join(session.review_due))
        if session.idle_tracks and not await self._already_reminded("study_idle", 0, today):
            await self._mark_reminded("study_idle", 0, today, escalation.DAILY_DEDUP_TTL)
            lines.append("💤 Nothing practised this week: " + ", ".join(session.idle_tracks))
        return lines, items

    async def _collect_travel_lines(self, today) -> list[str]:
        lines: list[str] = []
        for reminder in await self._travel_reminder_service.get_reminders():
            recent = [today - timedelta(days=offset) for offset in range(reminder.dedup_days)]
            if any([await self._already_reminded(reminder.kind, reminder.entity_id, day) for day in recent]):
                continue
            await self._mark_reminded(reminder.kind, reminder.entity_id, today, escalation.DAILY_DEDUP_TTL)
            lines.append(f"\u2708\ufe0f {reminder.text}")
        return lines

    async def _collect_culture_lines(self, today) -> list[str]:
        if self._culture_reminder_service is None:
            return []
        lines: list[str] = []
        for reminder in await self._culture_reminder_service.get_reminders():
            recent = [today - timedelta(days=offset) for offset in range(reminder.dedup_days)]
            if any([await self._already_reminded(reminder.kind, reminder.entity_id, day) for day in recent]):
                continue
            # The marker must live as long as the window it is looked up in.
            await self._mark_reminded(reminder.kind, reminder.entity_id, today, timedelta(days=reminder.dedup_days))
            lines.append(f"\U0001f3ad {reminder.text}")
        return lines

    async def _is_escalation_snoozed(self, task_id: int) -> bool:
        existing = await self._working_memory_repo.list(
            WorkingMemoryFilters(key=undated_escalation_snooze_key(task_id), expired="active", limit=1)
        )
        return bool(existing)

    async def _already_reminded(self, kind: str, entity_id: int, today) -> bool:
        key = f"{REMINDER_MARKER}:{kind}:{entity_id}:{today.isoformat()}"
        existing = await self._working_memory_repo.list(
            WorkingMemoryFilters(key=key, expired="active", limit=1)
        )
        return bool(existing)

    async def _mark_reminded(self, kind: str, entity_id: int, today, ttl: timedelta) -> None:
        # Upsert: the key is unique and expired rows linger, so re-reminding the same
        # entity later the same day must refresh expires_at instead of failing the insert.
        key = f"{REMINDER_MARKER}:{kind}:{entity_id}:{today.isoformat()}"
        await self._working_memory_repo.upsert(
            WorkingMemoryCreate(key=key, value="reminded", expires_at=datetime.now(timezone.utc) + ttl)
        )
