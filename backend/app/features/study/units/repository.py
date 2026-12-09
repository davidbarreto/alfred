import datetime

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.plans.repository import new_item
from app.features.study.plans.tables import StudyPlanItem, StudyPlanUnit
from app.features.study.units.schemas import StudyUnitCreate
from app.shared.utils.timezone import local_today

_UNIT_FIELDS = {"title", "concept", "material", "objective"}


class UnitHasLogsError(Exception):
    """Raised when deleting a unit whose items have practice logs."""

    def __init__(self) -> None:
        super().__init__("This unit's items have practice logs: it cannot be deleted")


class StudyUnitRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_unit(self, unit_id: int) -> StudyPlanUnit | None:
        result = await self._session.execute(select(StudyPlanUnit).where(StudyPlanUnit.id == unit_id))
        return result.scalars().first()

    async def add_unit(self, plan_id: int, data: StudyUnitCreate, ordered: list[StudyPlanUnit], index: int) -> int:
        """Insert a locked unit with its items at `index` of `ordered` (the plan's units), renumbering positions."""
        unit = StudyPlanUnit(plan_id=plan_id, status="locked", position=index, **data.model_dump(include=_UNIT_FIELDS))
        self._session.add(unit)
        for position, other in enumerate(ordered[:index] + [unit] + ordered[index:]):
            other.position = position
        await self._session.flush()
        today = local_today()
        self._session.add_all(new_item(item, today, plan_id=plan_id, unit_id=unit.id) for item in data.items)
        await self._session.commit()
        return unit.id

    async def update_unit(self, unit: StudyPlanUnit, changes: dict) -> StudyPlanUnit:
        for name, value in changes.items():
            setattr(unit, name, value)
        await self._session.commit()
        return unit

    async def set_positions(self, positions: list[tuple[StudyPlanUnit, int]]) -> None:
        for unit, position in positions:
            unit.position = position
        await self._session.commit()

    async def delete_unit(self, unit_id: int) -> None:
        """The unit and its items; refused as a whole when an item has practice logs."""
        try:
            await self._session.execute(delete(StudyPlanItem).where(StudyPlanItem.unit_id == unit_id))
            await self._session.execute(delete(StudyPlanUnit).where(StudyPlanUnit.id == unit_id))
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise UnitHasLogsError from exc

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
