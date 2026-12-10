import datetime

from sqlalchemy import case, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.features.study.plans.schemas import (
    ITEM_CREATE_FIELDS,
    StudyPlanCreate,
    StudyPlanFilters,
    StudyPlanItemCreate,
)
from app.features.study.plans.tables import StudyPlan, StudyPlanItem, StudyPlanUnit
from app.features.study.scheduling import practice
from app.features.study.tags.repository import StudyTagRepository
from app.shared.utils.timezone import local_today

_OPEN_STATUSES = ("backlog", "active")
_CLOSED_STATUSES = ("completed", "abandoned")
_PRIORITY_RANK = case({"high": 0, "medium": 1, "low": 2}, value=StudyPlan.priority, else_=3)
_WITH_ITEMS_AND_TAGS = (selectinload(StudyPlan.items), selectinload(StudyPlan.tags))


class PlanHasLogsError(Exception):
    """Raised when deleting a plan whose items have practice logs (abandon it instead)."""

    def __init__(self) -> None:
        super().__init__("This plan has practice logs; abandon it instead of deleting it")


def new_item(item: StudyPlanItemCreate, today: datetime.date, **overrides) -> StudyPlanItem:
    """A plan item row from its create schema, with its first due date (`overrides` sets e.g. plan_id, unit_id)."""
    return StudyPlanItem(
        **({name: getattr(item, name) for name in ITEM_CREATE_FIELDS} | overrides),
        due_at=practice.initial_due_at(item.kind, item.cadence_rule, today),
        fsrs_state="new" if item.kind == "maintenance" else None,
    )


class StudyPlanRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._tags = StudyTagRepository(session)

    async def get_plan(self, plan_id: int) -> StudyPlan | None:
        """The plan with fresh items and units (populate_existing: units or items added in this session show up)."""
        result = await self._session.execute(
            select(StudyPlan)
            .options(*_WITH_ITEMS_AND_TAGS)
            .where(StudyPlan.id == plan_id)
            .execution_options(populate_existing=True)
        )
        return result.scalars().first()

    async def get_plans(self, filters: StudyPlanFilters) -> list[StudyPlan]:
        stmt = select(StudyPlan).options(*_WITH_ITEMS_AND_TAGS)
        if filters.status:
            stmt = stmt.where(StudyPlan.status == filters.status)
        if filters.closed is True:
            stmt = stmt.where(StudyPlan.status.in_(_CLOSED_STATUSES))
        elif filters.closed is False:
            stmt = stmt.where(StudyPlan.status.in_(_OPEN_STATUSES))
        if filters.track_id is not None:
            stmt = stmt.where(StudyPlan.track_id == filters.track_id)
        stmt = (
            stmt.order_by(StudyPlan.created_at.desc(), StudyPlan.id.desc())
            .limit(filters.limit)
            .offset(filters.offset)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_active_plans(self) -> list[StudyPlan]:
        result = await self._session.execute(
            select(StudyPlan)
            .options(*_WITH_ITEMS_AND_TAGS)
            .where(StudyPlan.status == "active")
            .order_by(StudyPlan.activated_at, StudyPlan.id)
        )
        return list(result.scalars().all())

    async def get_backlog_plans(self) -> list[StudyPlan]:
        """Next-to-activate first: highest priority, then oldest."""
        result = await self._session.execute(
            select(StudyPlan)
            .options(*_WITH_ITEMS_AND_TAGS)
            .where(StudyPlan.status == "backlog")
            .order_by(_PRIORITY_RANK, StudyPlan.created_at, StudyPlan.id)
        )
        return list(result.scalars().all())

    async def create_plan(self, data: StudyPlanCreate, status: str, units: list | None = None) -> StudyPlan:
        """The plan with its items; `units` (a path's, each with its own `items`) are created locked, in order."""
        units = units or []
        plan = StudyPlan(
            track_id=data.track_id,
            title=data.title,
            goal=data.goal,
            priority=data.priority,
            status=status,
            activated_at=datetime.datetime.now(datetime.timezone.utc) if status == "active" else None,
        )
        plan.tags = await self._tags.resolve_tags(data.tags)
        today = local_today()
        plan.items = [new_item(item, today) for item in data.items]
        self._session.add(plan)
        await self._session.flush()
        for position, unit_data in enumerate(units):
            unit = StudyPlanUnit(
                plan_id=plan.id, position=position, status="locked",
                **unit_data.model_dump(include={"title", "concept", "material", "objective"}),
            )
            self._session.add(unit)
            await self._session.flush()
            self._session.add_all(
                new_item(item, today, plan_id=plan.id, unit_id=unit.id) for item in unit_data.items
            )
        await self._session.commit()
        return await self.get_plan(plan.id)

    async def update_plan(self, plan: StudyPlan, changes: dict) -> StudyPlan:
        tags = changes.pop("tags", None)
        for name, value in changes.items():
            setattr(plan, name, value)
        if tags is not None:
            plan.tags = await self._tags.resolve_tags(tags)
        await self._session.commit()
        return await self.get_plan(plan.id)

    async def set_status(self, plan: StudyPlan, status: str) -> StudyPlan:
        now = datetime.datetime.now(datetime.timezone.utc)
        plan.status = status
        if status == "active":
            plan.activated_at = now
        if status == "completed":
            plan.completed_at = now
        await self._session.commit()
        return await self.get_plan(plan.id)

    async def delete_plan(self, plan_id: int) -> bool:
        """Items, then units, then the plan (units are RESTRICT); fails as a whole when an item has practice logs."""
        try:
            await self._session.execute(delete(StudyPlanItem).where(StudyPlanItem.plan_id == plan_id))
            await self._session.execute(delete(StudyPlanUnit).where(StudyPlanUnit.plan_id == plan_id))
            result = await self._session.execute(delete(StudyPlan).where(StudyPlan.id == plan_id))
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise PlanHasLogsError from exc
        return result.rowcount > 0

    async def get_tag_names(self) -> list[str]:
        return [tag.name for tag in await self._tags.get_tags()]
