from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.features.study.plans.tables import StudyPlan, StudyPlanItem


class StudyItemRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_item(self, item_id: int) -> StudyPlanItem | None:
        result = await self._session.execute(
            select(StudyPlanItem).options(selectinload(StudyPlanItem.plan)).where(StudyPlanItem.id == item_id)
        )
        return result.scalars().first()

    async def get_open_items(self) -> list[StudyPlanItem]:
        """Items that can be practised: not retired, in an active plan (plan loaded for its track)."""
        result = await self._session.execute(
            select(StudyPlanItem)
            .join(StudyPlan, StudyPlan.id == StudyPlanItem.plan_id)
            .options(selectinload(StudyPlanItem.plan))
            .where(StudyPlan.status == "active", StudyPlanItem.retired_at.is_(None))
            .order_by(StudyPlanItem.plan_id, StudyPlanItem.position, StudyPlanItem.id)
        )
        return list(result.scalars().all())

    async def add_item(self, plan_id: int, fields: dict) -> StudyPlanItem:
        item = StudyPlanItem(plan_id=plan_id, **fields)
        self._session.add(item)
        await self._session.commit()
        return await self.get_item(item.id)

    async def update_item(self, item: StudyPlanItem, changes: dict) -> StudyPlanItem:
        for name, value in changes.items():
            setattr(item, name, value)
        await self._session.commit()
        return await self.get_item(item.id)

    async def search_open_items(self, text: str, limit: int = 10) -> list[StudyPlanItem]:
        """Open items whose description contains `text` (case-insensitive)."""
        result = await self._session.execute(
            select(StudyPlanItem)
            .join(StudyPlan, StudyPlan.id == StudyPlanItem.plan_id)
            .options(selectinload(StudyPlanItem.plan))
            .where(
                StudyPlan.status == "active",
                StudyPlanItem.retired_at.is_(None),
                StudyPlanItem.description.ilike(f"%{text}%"),
            )
            .order_by(StudyPlanItem.id)
            .limit(limit)
        )
        return list(result.scalars().all())
