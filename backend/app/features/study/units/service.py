import datetime
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.plans.repository import StudyPlanRepository
from app.features.study.plans.schemas import StudyPlanRead
from app.features.study.plans.tables import StudyPlan
from app.features.study.scheduling import units as unit_rules
from app.features.study.units.repository import StudyUnitRepository

logger = logging.getLogger(__name__)


class InvalidUnitActionError(Exception):
    """The action does not apply to the unit as it is (not current, plan not active, ...)."""


class StudyUnitService:
    """Path units: unlocking in order and what passing a unit does to its items."""

    def __init__(self, session: AsyncSession) -> None:
        self._repo = StudyUnitRepository(session)
        self._plans = StudyPlanRepository(session)

    async def start_first_unit(self, plan: StudyPlan) -> StudyPlan:
        """An active path with no current unit unlocks its next locked one (on activation, or after a unit is added
        to a path whose units were all done). Plans without units are returned unchanged."""
        if plan.status != "active" or unit_rules.current_unit(plan.units) is not None:
            return plan
        first = unit_rules.next_locked(plan.units)
        if first is None:
            return plan
        await self._repo.advance(None, first, [])
        logger.info("Study unit started: id=%d plan_id=%d", first.id, plan.id)
        return await self._plans.get_plan(plan.id)

    async def reach_unit(self, unit_id: int) -> StudyPlanRead | None:
        """Mark the current unit done and unlock the next one; its unreached drills move to maintenance.

        Returns the updated plan (`completion_suggested` once the last unit is done), or None when the unit is unknown.
        """
        unit = await self._repo.get_unit(unit_id)
        if unit is None:
            logger.debug("Study unit reached: id=%d not found", unit_id)
            return None
        if unit.status != "current":
            raise InvalidUnitActionError(f"Only the current unit can be reached; this one is {unit.status}")
        plan = await self._plans.get_plan(unit.plan_id)
        if plan.status != "active":
            raise InvalidUnitActionError(f"The plan is {plan.status}")
        now = datetime.datetime.now(datetime.timezone.utc)
        started = unit_rules.next_locked(plan.units)
        moved = unit_rules.reached_item_changes(unit.id, plan.items, now)
        await self._repo.advance(unit, started, moved)
        logger.info(
            "Study unit reached: id=%d plan_id=%d next=%s drills_to_maintenance=%d",
            unit.id, plan.id, started.id if started else None, len(moved),
        )
        return StudyPlanRead.model_validate(await self._plans.get_plan(plan.id))
