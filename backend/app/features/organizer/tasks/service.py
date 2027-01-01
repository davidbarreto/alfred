import logging
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.protocols.storage import StorageProvider
from app.features.organizer.time_off.service import TimeOffService, excused_by_time_off
from app.features.organizer.tasks.tables import Task
from app.features.organizer.tasks.board import build_board
from app.features.organizer.tasks.schemas import (
    CompletionStatus,
    TaskBoardRead,
    TaskCompletionRead,
    TaskCompletionUpdate,
    TaskCreate,
    TaskRead,
    TaskUpdate,
    TaskFilters,
)
from app.features.organizer.tasks.recurrence import (
    compute_streak,
    cycle_lead,
    is_done_in_cycle,
    is_long_cycle,
    missed_count,
    next_deadline,
    previous_deadline,
)
from app.features.organizer.tasks.repository import TaskRepository
from app.features.core.embeddings.schemas import EmbeddingCreate
from app.features.core.embeddings.service import EmbeddingService
from app.features.planning.saved_plans.marking import mark_block_done
from app.shared.utils.timezone import local_now, local_today

if TYPE_CHECKING:  # the planning repository imports every table a block can point at
    from app.features.planning.saved_plans.service import SavedPlanService

logger = logging.getLogger(__name__)

_SOURCE_TYPE = "task"

# Planning fields live only in Alfred's DB. NotionStorageProvider forwards every non-null key
# of a record to Notion, so they must never reach the provider.
_ALFRED_ONLY_FIELDS = frozenset({"estimate_minutes", "context", "available_from"})


class CompletionConflictError(Exception):
    """Another completion already exists for the requested occurrence date."""


def _cycle_update(task, deadline: datetime) -> TaskUpdate:
    """Move a recurring task to the cycle ending at `deadline`; a long-cycle task's window
    (`available_from`) moves with it, keeping the same lead."""
    if task.available_from is not None and is_long_cycle(task.recurrence_rule):
        return TaskUpdate(deadline=deadline, available_from=deadline - (task.deadline - task.available_from))
    return TaskUpdate(deadline=deadline)


class TaskService:

    def __init__(
        self,
        provider: StorageProvider,
        session: AsyncSession,
        embedding_service: EmbeddingService | None = None,
        saved_plan_service: "SavedPlanService | None" = None,
    ) -> None:
        self._provider = provider
        self._session = session
        self._repo = TaskRepository(session)
        self._time_off = TimeOffService(session)
        self._embedding_service = embedding_service
        self._saved_plans = saved_plan_service

    async def get_task(self, task_id: int) -> TaskRead | None:
        task_orm = await self._repo.get_task(task_id)
        if task_orm is None:
            return None
        task_read = TaskRead.model_validate(task_orm)
        await self._add_recurrence_stats([task_read], local_today())
        return task_read

    async def get_tasks(self, filters: TaskFilters) -> list[TaskRead]:
        tasks_orm = await self._repo.get_tasks(filters)
        task_reads = [TaskRead.model_validate(t) for t in tasks_orm]
        await self._add_recurrence_stats(task_reads, local_today())

        # Stable sort: pending tasks first, then done ones (DONE status or a recurring task
        # already done this cycle), each group keeping the repository's urgency/priority order.
        task_reads.sort(key=lambda t: t.status == "DONE" or t.is_done_in_cycle)
        return task_reads

    async def _add_recurrence_stats(
        self, task_reads: list[TaskRead], today: date
    ) -> tuple[dict[int, list[date]], dict[int, set[date]]]:
        """Fill the completion-derived fields of the recurring tasks.

        Returns their completion dates (skips included) and, apart, the skipped dates.
        """
        recurring_ids = [t.id for t in task_reads if t.recurrence_rule is not None]
        if not recurring_ids:
            return {}, {}
        completed_today = await self._repo.get_completed_task_ids_for_date(recurring_ids, today)
        completions_map = await self._repo.get_completions_by_task(recurring_ids)
        skipped_map = await self._repo.get_skipped_dates(recurring_ids)
        excused = await self._excused_by_time_off(task_reads, completions_map, today)
        for task in task_reads:
            rule = task.recurrence_rule
            if rule is None:
                continue
            task.is_done_today = task.id in completed_today
            dates = completions_map.get(task.id, [])
            skipped = skipped_map.get(task.id, set())
            done = [d for d in dates if d not in skipped]
            task.total_completions = len(done)
            off = excused.get(task.id, set()) - set(dates)
            task.streak = compute_streak([*dates, *off], rule, today, skipped | off)
            task.missed_count = missed_count(rule, [*dates, *off], today)
            task.is_done_in_cycle = is_done_in_cycle(rule, dates, today, task.deadline, task.available_from)
            task.is_skipped_in_cycle = task.is_done_in_cycle and not is_done_in_cycle(
                rule, done, today, task.deadline, task.available_from
            )
        return completions_map, skipped_map

    async def _excused_by_time_off(
        self, task_reads: list[TaskRead], completions: dict[int, list[date]], today: date
    ) -> dict[int, set[date]]:
        return await excused_by_time_off(
            self._time_off, [(t.id, t.recurrence_rule, t.tags) for t in task_reads], completions, today
        )

    async def get_board(self) -> TaskBoardRead:
        today = local_today()
        open_orm = await self._repo.get_open_tasks()
        open_ids = {t.id for t in open_orm}
        closed_orm = [
            *await self._repo.get_tasks_completed_on(today),
            *await self._repo.get_tasks_cancelled_on(today),
        ]
        closed_orm = [t for t in closed_orm if t.id not in open_ids]
        task_reads = [TaskRead.model_validate(t) for t in [*open_orm, *closed_orm]]
        completions, skipped = await self._add_recurrence_stats(task_reads, today)
        last_done_at = await self._repo.get_last_completed_at(list(completions))
        logger.debug("Task board: open=%d closed_today=%d", len(open_orm), len(closed_orm))
        return build_board(task_reads, completions, skipped, last_done_at, today)

    async def get_completed_one_offs(self, limit: int, offset: int) -> list[TaskRead]:
        tasks = await self._repo.get_completed_one_offs(limit, offset)
        return [TaskRead.model_validate(t) for t in tasks]

    async def get_distinct_tags(self) -> list[str]:
        return await self._repo.get_distinct_tags()

    async def create_task(self, task_create: TaskCreate) -> TaskRead:
        task_record = await self._provider.create(
            task_create.model_dump(exclude=_ALFRED_ONLY_FIELDS), self._session
        )
        task_orm = await self._repo.create_task(task_create, task_record["id"])
        logger.info("Task created: id=%d title=%r", task_orm.id, task_create.title)
        if self._embedding_service:
            self._embedding_service.embed_background(
                EmbeddingCreate(source_type=_SOURCE_TYPE, source_id=task_orm.id, content=task_orm.title)
            )
        return TaskRead.model_validate(task_orm)

    async def update_task(self, task_id: int, task_update: TaskUpdate) -> TaskRead | None:
        task = await self._repo.get_task(task_id)
        if task is None:
            logger.debug("Task update: id=%d not found", task_id)
            return None

        update_data = task_update.model_dump(exclude_unset=True)
        # Escalation is derived from the deadline, so editing it invalidates whatever
        # urgency was computed against the old value -- clear it here (unless the
        # caller is explicitly setting urgency in the same call) and let the next
        # reminder run re-escalate it if it's still overdue.
        if "deadline" in update_data and "urgency" not in update_data and task.urgency == "URGENT":
            update_data["urgency"] = "NORMAL"
            task_update = TaskUpdate(**update_data)
            logger.info("Task urgency reset on deadline change: id=%d", task_id)

        provider_data = {k: v for k, v in update_data.items() if k not in _ALFRED_ONLY_FIELDS}
        if provider_data:
            await self._provider.update(task.provider_id, provider_data, self._session)
        task_orm = await self._repo.update_task(task_id, task_update)
        logger.info("Task updated: id=%d fields=%s", task_id, list(update_data.keys()))
        if self._embedding_service and task_update.title is not None:
            self._embedding_service.embed_background(
                EmbeddingCreate(source_type=_SOURCE_TYPE, source_id=task_id, content=task_orm.title)
            )
        return TaskRead.model_validate(task_orm)

    async def complete_task(
        self, task_id: int, occurrence_date: date | None = None, backdate: bool = False
    ) -> TaskRead | TaskCompletionRead | None:
        task = await self._repo.get_task(task_id)
        if task is None:
            return None

        if occurrence_date is not None and occurrence_date > local_today():
            raise ValueError("Completion date cannot be in the future.")

        if task.recurrence_rule is None:
            if occurrence_date is None:
                task_orm = await self._repo.complete_task(task_id)
            else:
                task_orm = await self._repo.complete_task(task_id, occurrence_date)
            if task_orm.urgency == "URGENT":
                task_orm = await self._repo.update_task(task_id, TaskUpdate(urgency="NORMAL"))
                logger.info("Task urgency reset on completion: id=%d", task_id)
            logger.info("Task completed (non-recurring): id=%d", task_id)
            await mark_block_done(self._saved_plans, "task", task_id, occurrence_date or local_today(), local_now())
            result = TaskRead.model_validate(task_orm)
            result.is_done_today = True
            return result

        occ_date = occurrence_date or local_today()
        existing = await self._repo.get_completion(task_id, occ_date)
        if existing is not None:
            if existing.status == "DONE":
                return TaskCompletionRead.model_validate(existing)
            # It was done after all: the completion takes the place of the skip.
            await self._repo.delete_completion(existing)

        # completed_at normally records when the user clicked; backdate records
        # that the task was actually done on the occurrence date (forgot to tick it).
        completion = await self._close_occurrence(task, occ_date, occ_date if backdate else None)
        await mark_block_done(self._saved_plans, "task", task_id, occ_date, local_now())
        return TaskCompletionRead.model_validate(completion)

    async def skip_task(
        self, task_id: int, occurrence_date: date | None = None
    ) -> TaskRead | TaskCompletionRead | None:
        """Close a task without doing it: a recurring one skips one cycle, a one-off is cancelled."""
        task = await self._repo.get_task(task_id)
        if task is None:
            return None
        if task.status == "CANCELLED" or (task.recurrence_rule is None and task.status == "DONE"):
            raise ValueError(f"Task is already in terminal state: {task.status.lower()}")

        if task.recurrence_rule is None:
            logger.info("Task skipped (non-recurring): id=%d", task_id)
            return await self.update_task(task_id, TaskUpdate(status="CANCELLED", urgency="NORMAL"))

        if occurrence_date is not None and occurrence_date > local_today():
            raise ValueError("Skip date cannot be in the future.")
        occ_date = occurrence_date or local_today()
        existing = await self._repo.get_completion(task_id, occ_date)
        if existing is not None:
            if existing.status == "SKIPPED":
                return TaskCompletionRead.model_validate(existing)
            raise ValueError(f"Task is already done for {occ_date.isoformat()}; change it in its history.")
        completion = await self._close_occurrence(task, occ_date, status="SKIPPED")
        return TaskCompletionRead.model_validate(completion)

    async def _close_occurrence(
        self, task: Task, occ_date: date, completed_on: date | None = None,
        status: CompletionStatus = "DONE",
    ):
        """Record one cycle of a recurring task as done or skipped and move it to the next."""
        task_id = task.id
        completion = await self._repo.complete_occurrence(task_id, occ_date, completed_on, status)
        if task.urgency == "URGENT":
            # A closed occurrence resets urgency so the next cycle starts fresh --
            # otherwise a recurring task escalated once (age or overdue) stays flagged
            # URGENT forever, since created_at/recurrence never change on their own.
            await self._repo.update_task(task_id, TaskUpdate(urgency="NORMAL"))
            logger.info("Task urgency reset on occurrence completion: id=%d", task_id)
        logger.info("Task occurrence closed: id=%d occurrence_date=%s status=%s", task_id, occ_date, status)
        if task.deadline is not None:
            # A recurring task's deadline marks its current cycle; move it on so it never goes stale.
            lead = cycle_lead(task.deadline, task.available_from)
            advanced = next_deadline(task.deadline, task.recurrence_rule, occ_date, lead)
            if advanced > task.deadline:
                await self.update_task(task_id, _cycle_update(task, advanced))
                logger.info("Recurring task deadline advanced: id=%d", task_id)
        return completion

    async def update_completion(
        self, task_id: int, completion_id: int, data: TaskCompletionUpdate
    ) -> TaskCompletionRead | None:
        completion = await self._repo.get_task_completion(task_id, completion_id)
        if completion is None:
            logger.debug("Completion update: task_id=%d completion_id=%d not found", task_id, completion_id)
            return None

        today = local_today()
        if any(d is not None and d > today for d in (data.occurrence_date, data.completed_on)):
            raise ValueError("Completion dates cannot be in the future.")

        new_occ = data.occurrence_date
        if new_occ is not None and new_occ != completion.occurrence_date:
            if await self._repo.get_completion(task_id, new_occ) is not None:
                raise CompletionConflictError(f"A completion already exists for {new_occ.isoformat()}.")

        updated = await self._repo.update_completion(completion, new_occ, data.completed_on, data.status)
        logger.info(
            "Task completion updated: task_id=%d completion_id=%d fields=%s",
            task_id, completion_id, list(data.model_dump(exclude_unset=True).keys()),
        )
        return TaskCompletionRead.model_validate(updated)

    async def delete_completion(self, task_id: int, completion_id: int) -> bool:
        """Undo a completion. Returns False when it does not exist.

        When it is the task's latest completion, the deadline that completing it advanced is moved
        back too. Urgency is not restored: a reset to NORMAL is what the next escalation re-derives.
        """
        completion = await self._repo.get_task_completion(task_id, completion_id)
        if completion is None:
            logger.debug("Completion delete: task_id=%d completion_id=%d not found", task_id, completion_id)
            return False

        task = await self._repo.get_task(task_id)
        completions = await self._repo.get_task_completions(task_id)
        is_latest = bool(completions) and completions[0].id == completion.id
        occ_date = completion.occurrence_date

        await self._repo.delete_completion(completion)
        logger.info("Task completion deleted: task_id=%d completion_id=%d occurrence_date=%s", task_id, completion_id, occ_date)

        if is_latest and task is not None and task.recurrence_rule is not None and task.deadline is not None:
            lead = cycle_lead(task.deadline, task.available_from)
            previous = previous_deadline(task.deadline, task.recurrence_rule, occ_date, lead)
            if previous is not None:
                await self.update_task(task_id, _cycle_update(task, previous))
                logger.info("Recurring task deadline restored: id=%d", task_id)
        return True

    async def get_completions_history(self, days: int) -> list[TaskCompletionRead]:
        since = local_today() - timedelta(days=days)
        completions = await self._repo.get_all_completions_since(since)
        return [TaskCompletionRead.model_validate(c) for c in completions]

    async def get_task_completions(self, task_id: int) -> list[TaskCompletionRead] | None:
        task = await self._repo.get_task(task_id)
        if task is None:
            return None
        completions = await self._repo.get_task_completions(task_id)
        return [TaskCompletionRead.model_validate(c) for c in completions]

    async def cancel_task(self, task_id: int) -> TaskRead | None:
        task = await self._repo.get_task(task_id)
        if task is None:
            return None

        if task.recurrence_rule is None:
            raise ValueError("Task is not recurring. Use /done instead.")

        if task.status in ("DONE", "CANCELLED"):
            raise ValueError(f"Task is already in terminal state: {task.status.lower()}")

        task_orm = await self._repo.update_task(task_id, TaskUpdate(status="CANCELLED"))
        logger.info("Task cancelled: id=%d", task_id)
        return TaskRead.model_validate(task_orm)

    async def delete_task(self, task_id: int) -> None:
        task = await self._repo.get_task(task_id)
        if task:
            await self._provider.delete(task.provider_id, self._session)
            await self._repo.delete_task(task_id)
            logger.info("Task deleted: id=%d", task_id)
            if self._embedding_service:
                try:
                    await self._embedding_service.delete_by_source(_SOURCE_TYPE, task_id)
                except Exception as exc:
                    logger.warning("Task embedding delete failed: id=%d error=%s", task_id, exc)
