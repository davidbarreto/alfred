import datetime
import logging
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.overload.service import OverloadService
from app.features.organizer.calendar_events.schemas import EventFilters
from app.features.organizer.calendar_events.service import CalendarEventService
from app.features.planning import timeline
from app.features.study.budget.service import StudyBudgetService
from app.features.study.items.repository import StudyItemRepository
from app.features.study.logs.repository import StudyLogRepository
from app.features.study.scheduling import budget as budget_math
from app.features.study.scheduling import practice, session
from app.features.study.scheduling import units as unit_rules
from app.features.study.scheduling.budget import TrackBudget
from app.features.study.scheduling.session import SessionItem
from app.features.study.settings.service import StudySettingsService
from app.features.study.today.schemas import (
    StudyBudgetRead,
    StudyTodayItem,
    StudyTodayRead,
    StudyTrackBudgetRead,
)
from app.features.study.tracks.service import StudyTrackService
from app.shared.utils.time_text import weekday_key
from app.shared.utils.timezone import local_today

if TYPE_CHECKING:  # the pause service imports the reminders, which import this service
    from app.features.core.pause.service import GlobalPauseService

logger = logging.getLogger(__name__)

_IDLE_DAYS = 7


class StudyTodayService:
    """Works out today's practice session and the weekly budget picture, from fixed rules (no LLM)."""

    def __init__(
        self,
        session: AsyncSession,
        event_service: CalendarEventService,
        overload_service: OverloadService,
        pause_service: "GlobalPauseService | None",
    ) -> None:
        self._budget = StudyBudgetService(session)
        self._items = StudyItemRepository(session)
        self._logs = StudyLogRepository(session)
        self._settings = StudySettingsService(session)
        self._tracks = StudyTrackService(session)
        self._events = event_service
        self._overload = overload_service
        self._pause = pause_service

    async def get_budget(self, today: datetime.date | None = None) -> StudyBudgetRead:
        today = today or local_today()
        return await self._budget_read(today, await self._budget.track_budgets(today))

    async def _budget_read(self, today: datetime.date, rows: list[TrackBudget]) -> StudyBudgetRead:
        settings = await self._settings.get()
        idle = await self._idle_track_ids(today)
        return StudyBudgetRead(
            week_start=budget_math.week_start(today),
            weekly_minutes=settings.weekly_minutes,
            logged=sum(r.logged for r in rows),
            committed=sum(r.committed for r in rows),
            tracks=[
                StudyTrackBudgetRead(
                    track_id=r.track_id, name=r.name, share=r.share, logged=r.logged, committed=r.committed,
                    deficit=r.deficit, paused=r.paused, idle=r.track_id in idle,
                )
                for r in rows
            ],
        )

    async def get_today(self, today: datetime.date | None = None) -> StudyTodayRead:
        today = today or local_today()
        settings = await self._settings.get()
        rows = await self._budget.track_budgets(today)
        week = await self._budget_read(today, rows)
        mode, reason = session.session_mode(
            paused=self._pause is not None and await self._pause.is_paused(),
            rest_day=weekday_key(today) in settings.rest_days,
            busy_hours=await self._busy_hours(today),
            busy_day_hours=settings.busy_day_hours,
            overloaded=(await self._overload.snapshot()).level == "overloaded",
        )
        open_items = await self._items.get_open_items()
        candidates = [item for item in open_items if practice.is_due(practice.schedule_of(item), today)]
        picks = session.build_session(
            mode,
            [
                SessionItem(
                    item_id=i.id, track_id=i.plan.track_id, kind=i.kind, minutes=i.minutes,
                    overdue_days=_overdue_days(i, today), in_current_unit=_in_current_unit(i), position=i.position,
                    role=i.role,
                )
                for i in candidates
            ],
            rows,
            settings.daily_max_minutes,
            path_track_ids=frozenset(
                i.plan.track_id for i in open_items if unit_rules.current_unit(i.plan.units) is not None
            ),
        )
        by_id = {i.id: i for i in candidates}
        names = {r.track_id: r.name for r in rows}
        items = [
            StudyTodayItem(
                item_id=p.item_id, plan_id=by_id[p.item_id].plan_id, plan_title=by_id[p.item_id].plan.title,
                track_id=p.track_id, track_name=names[p.track_id], description=by_id[p.item_id].description,
                url=by_id[p.item_id].url, kind=by_id[p.item_id].kind, role=by_id[p.item_id].role,
                minutes=p.minutes, objective=by_id[p.item_id].objective,
            )
            for p in picks
        ]
        logger.debug("Study today built: mode=%s items=%d", mode, len(items))
        return StudyTodayRead(
            date=today, mode=mode, reason=reason, minutes=sum(p.minutes for p in picks), items=items, budget=week,
            review_due=await self._tracks.get_review_due(),
            idle_tracks=[t.name for t in week.tracks if t.idle],
        )

    async def _idle_track_ids(self, today: datetime.date) -> set[int]:
        """Active tracks with something to practise but no minutes logged in the last 7 days."""
        since = datetime.datetime.combine(today - datetime.timedelta(days=_IDLE_DAYS), datetime.time.min)
        until = datetime.datetime.combine(today + datetime.timedelta(days=1), datetime.time.min)
        recent = await self._logs.minutes_by_track(since, until)
        with_items = {item.plan.track_id for item in await self._items.get_open_items()}
        return {track_id for track_id in with_items if recent.get(track_id, 0) == 0}

    async def _busy_hours(self, today: datetime.date) -> float:
        """Hours covered by today's timed events that are not marked free (overlaps count once)."""
        start, end = timeline.day_bounds(today)
        events = await self._events.get_events(
            EventFilters(limit=200, start_from=start.replace(tzinfo=None), start_to=end.replace(tzinfo=None))
        )
        spans = [
            timeline.event_start_end(e) for e in timeline.events_for_day(events, today) if e.availability != "free"
        ]
        return timeline.merged_minutes(spans) / 60


def _in_current_unit(item) -> bool:
    """In the path's current unit, or path-wide (no unit) in a path that has a current unit."""
    if item.unit_id is not None:
        return item.unit is not None and item.unit.status == "current"
    return unit_rules.current_unit(item.plan.units) is not None


def _overdue_days(item, today: datetime.date) -> int:
    if item.due_at is None:
        return 0
    return max(0, (today - practice.to_local_date(item.due_at)).days)
