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
from app.features.study.plans.schemas import score_source
from app.features.study.scheduling import budget as budget_math
from app.features.study.scheduling import practice, session
from app.features.study.scheduling import units as unit_rules
from app.features.study.scheduling.budget import TrackBudget
from app.features.study.scheduling.session import SessionItem
from app.features.study.settings.service import StudySettingsService
from app.features.study.today.schemas import (
    StudyBudgetHistoryRead,
    StudyBudgetRead,
    StudyTodayItem,
    StudyTodayRead,
    StudyTrackBudgetRead,
    StudyTrackWeeksRead,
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

    async def get_budget_history(self, weeks: int, today: datetime.date | None = None) -> StudyBudgetHistoryRead:
        """Minutes logged per track per week against its share: how often a track runs over (the share is a guide)."""
        mondays, rows = await self._budget.weekly_minutes(today or local_today(), weeks)
        return StudyBudgetHistoryRead(
            weeks=mondays,
            tracks=[
                StudyTrackWeeksRead(**row, weeks_over=sum(1 for minutes in row["minutes"] if minutes > row["share"]))
                for row in rows
            ],
        )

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

    async def get_today(self, today: datetime.date | None = None, track_id: int | None = None) -> StudyTodayRead | None:
        """Today's session, or with `track_id` that track's session (None when it is not an active track)."""
        today = today or local_today()
        settings = await self._settings.get()
        rows = await self._budget.track_budgets(today)
        week = await self._budget_read(today, rows)
        if track_id is not None:
            return await self._track_today(today, track_id, rows, week)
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
            [_session_item(i, today) for i in candidates],
            rows,
            settings.daily_max_minutes,
            path_track_ids=frozenset(
                i.plan.track_id for i in open_items if unit_rules.current_unit(i.plan.units) is not None
            ),
        )
        by_id = {i.id: i for i in candidates}
        names = {r.track_id: r.name for r in rows}
        items = [_today_item(by_id[p.item_id], names[p.track_id], p.minutes) for p in picks]
        logger.debug("Study today built: mode=%s items=%d", mode, len(items))
        return StudyTodayRead(
            date=today, mode=mode, reason=reason, minutes=sum(p.minutes for p in picks), items=items, budget=week,
            review_due=await self._tracks.get_review_due(),
            idle_tracks=[t.name for t in week.tracks if t.idle],
        )

    async def _track_today(
        self, today: datetime.date, track_id: int, rows: list[TrackBudget], week: StudyBudgetRead
    ) -> StudyTodayRead | None:
        row = next((r for r in rows if r.track_id == track_id), None)
        if row is None:
            return None
        open_items = [i for i in await self._items.get_open_items() if i.plan.track_id == track_id]
        due = [i for i in open_items if practice.is_due(practice.schedule_of(i), today)]
        path_track = any(unit_rules.current_unit(i.plan.units) is not None for i in open_items)
        slot = max(1, row.share // 7)
        picks, extras = session.track_session([_session_item(i, today) for i in due], path_track, slot)
        by_id = {i.id: i for i in open_items}
        listed = {p.item_id for p in picks} | {e.item_id for e in extras}
        # Current-unit items already practised today (not due) are offered too: a unit is worked on as a whole.
        unit_extras = [i for i in open_items if i.id not in listed and _in_current_unit(i) and i.retired_at is None]
        items = [_today_item(by_id[p.item_id], row.name, p.minutes) for p in picks]
        items += [_today_item(by_id[e.item_id], row.name, e.minutes, extra=True) for e in extras]
        items += [_today_item(i, row.name, i.minutes, extra=True) for i in unit_extras]
        logger.debug("Study track session built: track_id=%d picks=%d extras=%d", track_id, len(picks), len(items) - len(picks))
        return StudyTodayRead(
            date=today, track_id=track_id, slot_minutes=slot, mode="normal", reason=None,
            minutes=sum(p.minutes for p in picks), items=items, budget=week,
            review_due=[name for name in await self._tracks.get_review_due() if name == row.name], idle_tracks=[],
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


def _session_item(item, today: datetime.date) -> SessionItem:
    return SessionItem(
        item_id=item.id, track_id=item.plan.track_id, kind=item.kind, minutes=item.minutes,
        overdue_days=_overdue_days(item, today), in_current_unit=_in_current_unit(item), position=item.position,
        role=item.role,
    )


def _today_item(item, track_name: str, minutes: int, extra: bool = False) -> StudyTodayItem:
    unit = item.unit if item.unit_id is not None else None
    return StudyTodayItem(
        item_id=item.id, plan_id=item.plan_id, plan_title=item.plan.title, track_id=item.plan.track_id,
        track_name=track_name, description=item.description, url=item.url, kind=item.kind, role=item.role,
        minutes=minutes, objective=item.objective, target=item.target, target_unit=item.target_unit,
        material=item.material, score=score_source(item.score_file, item.material),
        unit_title=unit.title if unit else None, unit_concept=unit.concept if unit else None, extra=extra,
    )


def _in_current_unit(item) -> bool:
    """In the path's current unit, or path-wide (no unit) in a path that has a current unit."""
    if item.unit_id is not None:
        return item.unit is not None and item.unit.status == "current"
    return unit_rules.current_unit(item.plan.units) is not None


def _overdue_days(item, today: datetime.date) -> int:
    if item.due_at is None:
        return 0
    return max(0, (today - practice.to_local_date(item.due_at)).days)
