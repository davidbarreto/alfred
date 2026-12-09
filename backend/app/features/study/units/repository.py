import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.plans.tables import StudyPlanItem, StudyPlanUnit


class StudyUnitRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_unit(self, unit_id: int) -> StudyPlanUnit | None:
        result = await self._session.execute(select(StudyPlanUnit).where(StudyPlanUnit.id == unit_id))
        return result.scalars().first()

    async def advance(
        self,
        done: StudyPlanUnit | None,
        started: StudyPlanUnit | None,
        item_changes: list[tuple[StudyPlanItem, dict]],
    ) -> None:
        """Close `done`, open `started` and apply the item changes in one transaction.

        The old unit is flushed as done before the new one becomes current: one `current` per plan is a unique index.
        """
        now = datetime.datetime.now(datetime.timezone.utc)
        if done is not None:
            done.status = "done"
            done.done_at = now
            await self._session.flush()
        if started is not None:
            started.status = "current"
            started.started_at = now
        for item, changes in item_changes:
            for name, value in changes.items():
                setattr(item, name, value)
        await self._session.commit()
