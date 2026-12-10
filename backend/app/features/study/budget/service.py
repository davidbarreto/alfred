import datetime
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.items.repository import StudyItemRepository
from app.features.study.logs.repository import StudyLogRepository
from app.features.study.plans.tables import StudyPlanItem
from app.features.study.scheduling import budget, practice
from app.features.study.scheduling.budget import TrackBudget
from app.features.study.settings.service import StudySettingsService
from app.features.study.tracks.repository import StudyTrackRepository

logger = logging.getLogger(__name__)


def item_cost(item: StudyPlanItem, today: datetime.date, unlocked_unit_id: int | None = None) -> int:
    """The item's weekly cost; `unlocked_unit_id` prices that unit's items as if it were already current."""
    locked = False if unlocked_unit_id is not None and item.unit_id == unlocked_unit_id else None
    return budget.weekly_cost(practice.schedule_of(item, locked=locked), item.minutes, today)


class StudyBudgetService:
    """The weekly minutes budget split between tracks, what is committed to each and what was logged so far."""

    def __init__(self, session: AsyncSession) -> None:
        self._tracks = StudyTrackRepository(session)
        self._items = StudyItemRepository(session)
        self._logs = StudyLogRepository(session)
        self._settings = StudySettingsService(session)

    async def track_budgets(self, today: datetime.date, exclude_plan_id: int | None = None) -> list[TrackBudget]:
        """One row per active track: share, minutes logged this week and minutes committed by active items."""
        tracks = [t for t in await self._tracks.get_tracks() if t.is_active]
        settings = await self._settings.get()
        shares = budget.track_shares({t.id: t.weekly_minutes for t in tracks}, settings.weekly_minutes)
        monday = budget.week_start(today)
        logged = await self._logs.minutes_by_track(
            datetime.datetime.combine(monday, datetime.time.min),
            datetime.datetime.combine(monday + datetime.timedelta(days=7), datetime.time.min),
        )
        committed: dict[int, int] = {}
        for item in await self._items.get_open_items():
            if item.plan_id == exclude_plan_id:
                continue
            track_id = item.plan.track_id
            committed[track_id] = committed.get(track_id, 0) + item_cost(item, today)
        return [
            TrackBudget(
                track_id=t.id, name=t.name, share=shares[t.id], logged=logged.get(t.id, 0),
                committed=committed.get(t.id, 0), paused=t.paused_until is not None and today <= t.paused_until,
            )
            for t in tracks
        ]

    async def weekly_minutes(self, today: datetime.date, weeks: int) -> tuple[list[datetime.date], list[dict]]:
        """The last `weeks` Monday-based weeks (oldest first, this week last) and, per active track, its share today
        and the minutes logged in each of those weeks."""
        tracks = [t for t in await self._tracks.get_tracks() if t.is_active]
        settings = await self._settings.get()
        shares = budget.track_shares({t.id: t.weekly_minutes for t in tracks}, settings.weekly_minutes)
        this_week = budget.week_start(today)
        mondays = [this_week - datetime.timedelta(weeks=back) for back in range(weeks - 1, -1, -1)]
        per_week = [
            await self._logs.minutes_by_track(
                datetime.datetime.combine(monday, datetime.time.min),
                datetime.datetime.combine(monday + datetime.timedelta(days=7), datetime.time.min),
            )
            for monday in mondays
        ]
        rows = [
            {"track_id": t.id, "name": t.name, "share": shares[t.id], "minutes": [week.get(t.id, 0) for week in per_week]}
            for t in tracks
        ]
        return mondays, rows

    async def fit_note(
        self,
        track_id: int,
        plan_items: list[StudyPlanItem],
        today: datetime.date,
        unlocked_unit_id: int | None = None,
    ) -> str | None:
        """Why a plan with these items does not fit its track's share this week, or None when it fits.

        For a path not yet started, `unlocked_unit_id` is the unit activation would unlock, priced as current.
        """
        cost = sum(item_cost(item, today, unlocked_unit_id) for item in plan_items)
        for row in await self.track_budgets(today):
            if row.track_id == track_id:
                return budget.fit_message(row.name, cost, row.committed, row.share)
        return None
