import datetime
import logging
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.planning.saved_plans.marking import mark_block_done
from app.features.study.items.repository import StudyItemRepository
from app.features.study.logs.repository import StudyLogRepository
from app.features.study.logs.schemas import StudyItemProgressRead, StudyLogCreate, StudyLogEntryRead, StudyLogRead
from app.features.study.plans.schemas import (
    ITEM_CREATE_FIELDS,
    StudyPlanItemCreate,
    StudyPlanItemRead,
    StudyPlanItemUpdate,
)
from app.features.study.scheduling import practice
from app.features.study.units.repository import StudyUnitRepository
from app.shared.utils.timezone import local_naive_now, local_timezone, local_today

if TYPE_CHECKING:  # the planning repository imports every table a block can point at
    from app.features.planning.saved_plans.service import SavedPlanService

logger = logging.getLogger(__name__)

# A log may be a few minutes ahead of the server clock (phone vs server), never more.
_FUTURE_TOLERANCE = datetime.timedelta(minutes=5)


class InvalidItemActionError(Exception):
    """The action does not apply to the item as it is (retired, wrong kind, a log in the future...)."""


class UnitNotInPlanError(ValueError):
    """The item names a unit that does not belong to its plan."""

    def __init__(self, unit_id: int, plan_id: int) -> None:
        super().__init__(f"Unit {unit_id} is not a unit of plan {plan_id}")


def item_progress(rows: list[tuple]) -> list[StudyItemProgressRead]:
    """(log, item, plan, track) rows, oldest first, folded per item in order of first practice. Values are the logged
    ones (BPM, %...); sessions without a value don't move first/last value."""
    progress: dict[int, dict] = {}
    for log, item, plan, track in rows:
        minutes = log.minutes or item.minutes
        entry = progress.get(item.id)
        if entry is None:
            entry = progress[item.id] = {
                "item_id": item.id, "item_description": item.description, "plan_id": plan.id,
                "plan_title": plan.title, "track_name": track.name, "sessions": 0, "minutes": 0,
                "first_at": log.done_at, "last_at": log.done_at, "first_value": None, "last_value": None,
                "target": item.target, "target_unit": item.target_unit,
            }
        entry["sessions"] += 1
        entry["minutes"] += minutes
        entry["last_at"] = log.done_at
        if log.value is not None:
            if entry["first_value"] is None:
                entry["first_value"] = log.value
            entry["last_value"] = log.value
    return [StudyItemProgressRead(**entry) for entry in progress.values()]


class StudyItemService:

    def __init__(self, session: AsyncSession, saved_plan_service: "SavedPlanService | None" = None) -> None:
        self._repo = StudyItemRepository(session)
        self._logs = StudyLogRepository(session)
        self._units = StudyUnitRepository(session)
        self._saved_plans = saved_plan_service

    async def get_item(self, item_id: int) -> StudyPlanItemRead | None:
        orm = await self._repo.get_item(item_id)
        return StudyPlanItemRead.model_validate(orm) if orm else None

    async def find_open_items(self, text: str) -> list[StudyPlanItemRead]:
        """Open items of active plans matching a description fragment (for naming an item in a command)."""
        return [StudyPlanItemRead.model_validate(o) for o in await self._repo.search_open_items(text)]

    async def _check_unit(self, unit_id: int | None, plan_id: int) -> None:
        if unit_id is None:
            return
        unit = await self._units.get_unit(unit_id)
        if unit is None or unit.plan_id != plan_id:
            raise UnitNotInPlanError(unit_id, plan_id)

    async def create_item(self, plan_id: int, data: StudyPlanItemCreate) -> StudyPlanItemRead:
        await self._check_unit(data.unit_id, plan_id)
        fields = {name: getattr(data, name) for name in ITEM_CREATE_FIELDS}
        fields["due_at"] = practice.initial_due_at(data.kind, data.cadence_rule, local_today())
        if data.kind == "maintenance":
            fields["fsrs_state"] = "new"
        orm = await self._repo.add_item(plan_id, fields)
        logger.info(
            "Study item created: id=%d plan_id=%d unit_id=%s kind=%s", orm.id, plan_id, orm.unit_id, orm.kind
        )
        return StudyPlanItemRead.model_validate(orm)

    async def update_item(self, item_id: int, data: StudyPlanItemUpdate) -> StudyPlanItemRead | None:
        orm = await self._repo.get_item(item_id)
        if orm is None:
            return None
        changes = data.model_dump(exclude_unset=True)
        if "unit_id" in changes:
            await self._check_unit(changes["unit_id"], orm.plan_id)
        if "cadence_rule" in changes and changes["cadence_rule"] is not None and orm.kind != "drill":
            raise InvalidItemActionError("Only drills have a cadence")
        if changes.get("cadence_rule"):
            changes["due_at"] = practice.initial_due_at("drill", changes["cadence_rule"], local_today())
        orm = await self._repo.update_item(orm, changes)
        logger.info("Study item updated: id=%d fields=%s", item_id, list(changes))
        return StudyPlanItemRead.model_validate(orm)

    async def log_item(self, item_id: int, data: StudyLogCreate, source: str) -> StudyLogRead | None:
        """Record a practice session and move the item's schedule (drill cadence, maintenance FSRS)."""
        orm = await self._repo.get_item(item_id)
        if orm is None:
            logger.debug("Study log: item id=%d not found", item_id)
            return None
        if orm.retired_at is not None:
            raise InvalidItemActionError("This item is retired")
        done_at = data.done_at or local_naive_now()
        if done_at > local_naive_now() + _FUTURE_TOLERANCE:
            raise InvalidItemActionError("A practice log cannot be in the future")
        changes = practice.after_log(practice.schedule_of(orm), done_at, data.rating)
        log = await self._logs.add_log({
            "item_id": item_id, "done_at": done_at, "minutes": data.minutes, "value": data.value,
            "rating": data.rating, "source": source, "note": data.note,
        })
        await self._repo.update_item(orm, changes)
        logger.info("Study practice logged: item_id=%d source=%s rating=%s", item_id, source, data.rating)
        await mark_block_done(
            self._saved_plans, "study_item", item_id, done_at.date(), done_at.replace(tzinfo=local_timezone())
        )
        return StudyLogRead.model_validate(log)

    async def skip_item(self, item_id: int) -> StudyPlanItemRead | None:
        """Hide the item until tomorrow. No log, no penalty: nothing about the schedule changes."""
        orm = await self._repo.get_item(item_id)
        if orm is None:
            return None
        if orm.retired_at is not None:
            raise InvalidItemActionError("This item is retired")
        orm = await self._repo.update_item(orm, {"snoozed_until": local_today() + datetime.timedelta(days=1)})
        logger.info("Study item skipped until tomorrow: id=%d", item_id)
        return StudyPlanItemRead.model_validate(orm)

    async def mark_objective_reached(self, item_id: int) -> StudyPlanItemRead | None:
        """The advisor's call: a drill's objective is reached, so it moves to spaced maintenance."""
        orm = await self._repo.get_item(item_id)
        if orm is None:
            return None
        if orm.kind != "drill" or orm.retired_at is not None:
            raise InvalidItemActionError("Only an active drill has an objective to reach")
        changes = practice.to_maintenance(practice.schedule_of(orm), datetime.datetime.now(datetime.timezone.utc))
        orm = await self._repo.update_item(orm, changes)
        logger.info("Study item objective reached, now maintenance: id=%d", item_id)
        return StudyPlanItemRead.model_validate(orm)

    async def retire_item(self, item_id: int) -> StudyPlanItemRead | None:
        orm = await self._repo.get_item(item_id)
        if orm is None:
            return None
        if orm.retired_at is None:
            orm = await self._repo.update_item(orm, {"retired_at": datetime.datetime.now(datetime.timezone.utc)})
            logger.info("Study item retired: id=%d", item_id)
        return StudyPlanItemRead.model_validate(orm)

    async def get_logs(self, item_id: int, limit: int = 50) -> list[StudyLogRead]:
        return [StudyLogRead.model_validate(log) for log in await self._logs.get_logs(item_id, limit)]

    async def get_progress(self, since: datetime.date, track_id: int | None = None) -> list[StudyItemProgressRead]:
        """Per item practised since a local date: sessions, minutes, first and last value (for the teacher)."""
        rows = await self._logs.get_logs_since(datetime.datetime.combine(since, datetime.time.min), track_id)
        return item_progress(rows)

    async def get_recent_logs(
        self, limit: int = 20, offset: int = 0, track_id: int | None = None, since: datetime.date | None = None
    ) -> list[StudyLogEntryRead]:
        start = datetime.datetime.combine(since, datetime.time.min) if since else None
        rows = await self._logs.get_recent_logs(limit, offset, track_id, start)
        return [
            StudyLogEntryRead(
                id=log.id, item_id=item.id, item_description=item.description, plan_id=plan.id, plan_title=plan.title,
                track_id=track.id, track_name=track.name, done_at=log.done_at, minutes=log.minutes or item.minutes,
                value=log.value, rating=log.rating, source=log.source, note=log.note,
            )
            for log, item, plan, track in rows
        ]
