import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.budget.service import StudyBudgetService
from app.features.study.plans.repository import PlanHasLogsError, StudyPlanRepository
from app.features.study.plans.schemas import (
    StudyPlanCreate,
    StudyPlanFilters,
    StudyPlanRead,
    StudyPlansOverview,
    StudyPlanUpdate,
)
from app.features.study.scheduling import units as unit_rules
from app.features.study.scores.service import delete_score_files
from app.features.study.units.schemas import StudyPathCreate
from app.features.study.units.service import StudyUnitService
from app.shared.protocols.audio import FileStorage
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

# Which statuses each action may start from.
_ALLOWED_TRANSITIONS = {
    "activate": {"backlog"},
    "complete": {"active"},
    "abandon": {"active", "backlog"},
}


class PlanDoesNotFitError(Exception):
    """Raised when activating a plan would push its track past its weekly share."""

    def __init__(self, note: str) -> None:
        self.note = note
        super().__init__(note)


class InvalidPlanTransitionError(Exception):
    """Raised when a plan action doesn't apply to the plan's current status."""

    def __init__(self, plan_id: int, status: str, action: str) -> None:
        self.plan_id = plan_id
        self.status = status
        self.action = action
        super().__init__(f"Cannot {action} plan {plan_id}: it is {status}")


class StudyPlanService:

    def __init__(self, session: AsyncSession, scores: FileStorage | None = None) -> None:
        """`scores` is where item score files live (deleted with their plan); None when this caller never deletes."""
        self._repo = StudyPlanRepository(session)
        self._budget = StudyBudgetService(session)
        self._units = StudyUnitService(session, scores)
        self._scores = scores

    async def get_plan(self, plan_id: int) -> StudyPlanRead | None:
        orm = await self._repo.get_plan(plan_id)
        return StudyPlanRead.model_validate(orm) if orm else None

    async def get_plans(self, filters: StudyPlanFilters) -> list[StudyPlanRead]:
        orms = await self._repo.get_plans(filters)
        return [StudyPlanRead.model_validate(orm) for orm in orms]

    async def get_active_plans(self) -> list[StudyPlanRead]:
        orms = await self._repo.get_active_plans()
        return [StudyPlanRead.model_validate(orm) for orm in orms]

    async def get_tag_names(self) -> list[str]:
        return await self._repo.get_tag_names()

    async def get_overview(self) -> StudyPlansOverview:
        active = await self._repo.get_active_plans()
        backlog = await self._repo.get_backlog_plans()
        return StudyPlansOverview(
            active=[StudyPlanRead.model_validate(orm) for orm in active],
            backlog=[StudyPlanRead.model_validate(orm) for orm in backlog],
        )

    async def create_plan(self, data: StudyPlanCreate) -> StudyPlanRead:
        """A new plan goes live when its weekly cost fits its track's share, otherwise it waits in the backlog."""
        return await self._go_live_if_it_fits(await self._repo.create_plan(data, status="backlog"))

    async def create_path(self, data: StudyPathCreate) -> StudyPlanRead:
        """A path: its units are created locked, in order; going live unlocks the first one. Priced like a plan, with
        only the path-wide items and the first unit's items (locked units cost nothing)."""
        return await self._go_live_if_it_fits(await self._repo.create_plan(data, status="backlog", units=data.units))

    async def _go_live_if_it_fits(self, orm) -> StudyPlanRead:
        note = await self._fit_note(orm)
        if note is None:
            orm = await self._activate(orm)
        logger.info(
            "Study plan created: id=%d title=%r status=%s items=%d units=%d",
            orm.id, orm.title, orm.status, len(orm.items), len(orm.units),
        )
        return StudyPlanRead.model_validate(orm).model_copy(update={"fit_note": note})

    async def activate_plan(self, plan_id: int) -> StudyPlanRead | None:
        orm = await self._get_for_action(plan_id, "activate")
        if orm is None:
            return None
        note = await self._fit_note(orm)
        if note is not None:
            raise PlanDoesNotFitError(note)
        orm = await self._activate(orm)
        logger.info("Study plan activated: id=%d title=%r", orm.id, orm.title)
        return StudyPlanRead.model_validate(orm)

    async def update_plan(self, plan_id: int, data: StudyPlanUpdate) -> StudyPlanRead | None:
        orm = await self._repo.get_plan(plan_id)
        if orm is None:
            logger.debug("Study plan update: id=%d not found", plan_id)
            return None
        changes = {key: value for key, value in data.model_dump(exclude_unset=True).items() if value is not None}
        orm = await self._repo.update_plan(orm, changes)
        logger.info("Study plan updated: id=%d fields=%s", plan_id, list(changes))
        return StudyPlanRead.model_validate(orm)

    async def complete_plan(self, plan_id: int) -> StudyPlanRead | None:
        orm = await self._get_for_action(plan_id, "complete")
        if orm is None:
            return None
        orm = await self._repo.set_status(orm, "completed")
        logger.info("Study plan completed: id=%d title=%r", orm.id, orm.title)
        return StudyPlanRead.model_validate(orm)

    async def abandon_plan(self, plan_id: int) -> StudyPlanRead | None:
        orm = await self._get_for_action(plan_id, "abandon")
        if orm is None:
            return None
        orm = await self._repo.set_status(orm, "abandoned")
        logger.info("Study plan abandoned: id=%d title=%r", orm.id, orm.title)
        return StudyPlanRead.model_validate(orm)

    async def delete_plan(self, plan_id: int) -> bool:
        plan = await self._repo.get_plan(plan_id)
        score_files = [item.score_file for item in plan.items] if plan else []
        try:
            deleted = await self._repo.delete_plan(plan_id)
        except PlanHasLogsError:
            logger.info("Study plan delete refused: id=%d has practice logs", plan_id)
            raise
        if deleted:
            await delete_score_files(self._scores, score_files)
            logger.info("Study plan deleted: id=%d", plan_id)
        else:
            logger.debug("Study plan delete: id=%d not found", plan_id)
        return deleted

    async def _fit_note(self, orm) -> str | None:
        """A path is priced with the unit activation would unlock (its other locked units cost nothing)."""
        unlocked = None if unit_rules.current_unit(orm.units) else unit_rules.next_locked(orm.units)
        return await self._budget.fit_note(
            orm.track_id, orm.items, local_today(), unlocked_unit_id=unlocked.id if unlocked else None
        )

    async def _activate(self, orm):
        """Make the plan active; a path also unlocks its first unit."""
        orm = await self._repo.set_status(orm, "active")
        return await self._units.start_first_unit(orm)

    async def _get_for_action(self, plan_id: int, action: str):
        orm = await self._repo.get_plan(plan_id)
        if orm is None:
            logger.debug("Study plan %s: id=%d not found", action, plan_id)
            return None
        if orm.status not in _ALLOWED_TRANSITIONS[action]:
            raise InvalidPlanTransitionError(plan_id, orm.status, action)
        return orm
