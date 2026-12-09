import datetime
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.plans.repository import StudyPlanRepository
from app.features.study.plans.schemas import StudyPlanItemRead, StudyPlanRead
from app.features.study.plans.tables import StudyPlan
from app.features.study.scheduling import units as unit_rules
from app.features.study.scores.service import delete_score_files
from app.features.study.units.repository import StudyUnitRepository, UnitHasLogsError
from app.features.study.units.schemas import StudyUnitCreate, StudyUnitUpdate, StudyUnitWithItemsRead
from app.shared.protocols.audio import FileStorage

logger = logging.getLogger(__name__)


class InvalidUnitActionError(Exception):
    """The action does not apply to the unit as it is (not current, plan not active, ...)."""


def units_with_items(plan: StudyPlan) -> list[StudyUnitWithItemsRead]:
    by_unit: dict[int, list] = {}
    for item in plan.items:
        if item.unit_id is not None:
            by_unit.setdefault(item.unit_id, []).append(StudyPlanItemRead.model_validate(item))
    return [
        StudyUnitWithItemsRead.model_validate(unit).model_copy(update={"items": by_unit.get(unit.id, [])})
        for unit in plan.units
    ]


def insert_index(units: list, position: int | None) -> int:
    """Where a new unit goes in the path's order: `position`, or the end; never before a current or done unit."""
    earliest = max((i + 1 for i, unit in enumerate(units) if unit.status != "locked"), default=0)
    index = len(units) if position is None else min(position, len(units))
    if index < earliest:
        raise InvalidUnitActionError(f"A new unit goes after the current one (position {earliest} or later)")
    return index


def reorder_positions(units: list, unit_ids: list[int]) -> list[tuple[object, int]]:
    """New positions for the locked units in `unit_ids` order, after every current and done unit."""
    locked = {unit.id: unit for unit in units if unit.status == "locked"}
    if sorted(unit_ids) != sorted(locked):
        raise InvalidUnitActionError(
            "Give every locked unit of the plan exactly once: " + ", ".join(str(i) for i in sorted(locked))
        )
    base = max((unit.position + 1 for unit in units if unit.status != "locked"), default=0)
    return [(locked[unit_id], base + offset) for offset, unit_id in enumerate(unit_ids)]


class StudyUnitService:
    """Path units: writing them, unlocking in order and what passing a unit does to its items."""

    def __init__(self, session: AsyncSession, scores: FileStorage | None = None) -> None:
        """`scores` is where item score files live (deleted with their unit); None when this caller never deletes."""
        self._repo = StudyUnitRepository(session)
        self._plans = StudyPlanRepository(session)
        self._scores = scores

    async def get_units(self, plan_id: int) -> list[StudyUnitWithItemsRead] | None:
        plan = await self._plans.get_plan(plan_id)
        return units_with_items(plan) if plan else None

    async def add_unit(self, plan_id: int, data: StudyUnitCreate) -> list[StudyUnitWithItemsRead] | None:
        """Insert a unit (locked) with its items; an active path with nothing current starts it right away."""
        plan = await self._plans.get_plan(plan_id)
        if plan is None:
            return None
        if plan.status in ("completed", "abandoned"):
            raise InvalidUnitActionError(f"The plan is {plan.status}")
        index = insert_index(plan.units, data.position)
        unit_id = await self._repo.add_unit(plan_id, data, list(plan.units), index)
        logger.info("Study unit added: id=%d plan_id=%d position=%d items=%d", unit_id, plan_id, index, len(data.items))
        plan = await self.start_first_unit(await self._plans.get_plan(plan_id))
        return units_with_items(plan)

    async def update_unit(self, unit_id: int, data: StudyUnitUpdate) -> StudyUnitWithItemsRead | None:
        unit = await self._repo.get_unit(unit_id)
        if unit is None:
            return None
        changes = data.model_dump(exclude_unset=True)
        for required in ("title", "objective"):  # can change, never be cleared
            if required in changes and changes[required] is None:
                del changes[required]
        await self._repo.update_unit(unit, changes)
        logger.info("Study unit updated: id=%d fields=%s", unit_id, list(changes))
        return await self._unit_read(unit.plan_id, unit_id)

    async def delete_unit(self, unit_id: int) -> bool:
        """Only a locked unit whose items were never logged (its items go with it)."""
        unit = await self._repo.get_unit(unit_id)
        if unit is None:
            return False
        if unit.status != "locked":
            raise InvalidUnitActionError(f"Only a locked unit can be deleted; this one is {unit.status}")
        plan = await self._plans.get_plan(unit.plan_id)
        score_files = [item.score_file for item in plan.items if item.unit_id == unit_id]
        try:
            await self._repo.delete_unit(unit_id)
        except UnitHasLogsError as exc:
            raise InvalidUnitActionError(str(exc)) from exc
        await delete_score_files(self._scores, score_files)
        logger.info("Study unit deleted: id=%d plan_id=%d", unit_id, unit.plan_id)
        return True

    async def reorder_units(self, plan_id: int, unit_ids: list[int]) -> list[StudyUnitWithItemsRead] | None:
        plan = await self._plans.get_plan(plan_id)
        if plan is None:
            return None
        await self._repo.set_positions(reorder_positions(plan.units, unit_ids))
        logger.info("Study units reordered: plan_id=%d order=%s", plan_id, unit_ids)
        return units_with_items(await self._plans.get_plan(plan_id))

    async def _unit_read(self, plan_id: int, unit_id: int) -> StudyUnitWithItemsRead:
        plan = await self._plans.get_plan(plan_id)
        return next(unit for unit in units_with_items(plan) if unit.id == unit_id)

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
