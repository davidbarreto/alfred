import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.logs.tables import StudyPracticeLog
from app.features.study.plans.tables import StudyPlan, StudyPlanItem
from app.features.study.tracks.tables import StudyTrack


class StudyLogRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_log(self, fields: dict) -> StudyPracticeLog:
        log = StudyPracticeLog(**fields)
        self._session.add(log)
        await self._session.commit()
        await self._session.refresh(log)
        return log

    async def get_logs(self, item_id: int, limit: int = 50) -> list[StudyPracticeLog]:
        result = await self._session.execute(
            select(StudyPracticeLog)
            .where(StudyPracticeLog.item_id == item_id)
            .order_by(StudyPracticeLog.done_at.desc(), StudyPracticeLog.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def minutes_by_track(self, start: datetime.datetime, end: datetime.datetime) -> dict[int, int]:
        """Minutes logged per track in [start, end) (local naive datetimes); a log without minutes counts the item's."""
        result = await self._session.execute(
            select(StudyPlan.track_id, func.sum(func.coalesce(StudyPracticeLog.minutes, StudyPlanItem.minutes)))
            .join(StudyPlanItem, StudyPlanItem.id == StudyPracticeLog.item_id)
            .join(StudyPlan, StudyPlan.id == StudyPlanItem.plan_id)
            .where(StudyPracticeLog.done_at >= start, StudyPracticeLog.done_at < end)
            .group_by(StudyPlan.track_id)
        )
        return {track_id: int(total) for track_id, total in result.all()}

    async def count_logs_between(self, start: datetime.datetime, end: datetime.datetime) -> int:
        result = await self._session.execute(
            select(func.count()).select_from(StudyPracticeLog)
            .where(StudyPracticeLog.done_at >= start, StudyPracticeLog.done_at < end)
        )
        return result.scalar_one()

    async def get_recent_logs(self, limit: int, offset: int) -> list[tuple]:
        """Newest first: (log, item, plan, track) rows."""
        result = await self._session.execute(
            select(StudyPracticeLog, StudyPlanItem, StudyPlan, StudyTrack)
            .join(StudyPlanItem, StudyPlanItem.id == StudyPracticeLog.item_id)
            .join(StudyPlan, StudyPlan.id == StudyPlanItem.plan_id)
            .join(StudyTrack, StudyTrack.id == StudyPlan.track_id)
            .order_by(StudyPracticeLog.done_at.desc(), StudyPracticeLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.all())
