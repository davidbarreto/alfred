from datetime import date, datetime, time, timedelta, timezone
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.organizer.tags.tables import Tag, tasks_tags
from app.features.organizer.tasks.tables import Task, TaskCompletion
from app.features.organizer.tasks.schemas import CompletionStatus, TaskCreate, TaskUpdate, TaskFilters
from app.shared.utils.timezone import local_naive_now, local_timezone
from app.shared.utils.tags import normalize_tag_name

_TASK_EXCLUDE = {"tags"}

_URGENCY_ORDER = case((Task.urgency == "URGENT", 0), else_=1)
_PRIORITY_ORDER = case(
    (Task.priority == "HIGH", 0),
    (Task.priority == "MEDIUM", 1),
    (Task.priority == "LOW", 2),
    else_=3,
)


class TaskRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_task(self, task_id: int) -> Task | None:
        result = await self._session.execute(
            select(Task)
            .options(selectinload(Task.tags))
            .where(Task.id == task_id, Task.deleted_at.is_(None))
        )
        return result.scalars().first()

    async def get_tasks(self, task_filter: TaskFilters) -> list[Task]:
        query = select(Task).options(selectinload(Task.tags)).where(Task.deleted_at.is_(None))
        if task_filter.status == "ACTIVE":
            query = query.where(Task.status.not_in(["DONE", "CANCELLED"]))
        elif task_filter.status != "ALL":
            query = query.where(Task.status == task_filter.status)
        if task_filter.priority != "ALL":
            query = query.where(Task.priority == task_filter.priority)
        if task_filter.q:
            query = query.where(Task.title.ilike(f"%{task_filter.q}%"))
        if task_filter.urgency != "ALL":
            query = query.where(Task.urgency == task_filter.urgency)
        if task_filter.context:
            query = query.where(Task.context == task_filter.context)
        if task_filter.available:
            query = query.where(or_(Task.available_from.is_(None), Task.available_from <= local_naive_now()))
        deadline_clauses = []
        if task_filter.deadline_from is not None:
            deadline_clauses.append(Task.deadline >= task_filter.deadline_from)
        if task_filter.deadline_to is not None:
            deadline_clauses.append(Task.deadline <= task_filter.deadline_to)
        if deadline_clauses:
            deadline_cond = and_(*deadline_clauses)
            if task_filter.include_recurring:
                query = query.where(or_(deadline_cond, Task.recurrence_rule.is_not(None)))
            else:
                query = query.where(deadline_cond)
        if task_filter.tags:
            query = query.where(Task.tags.any(Tag.name.in_(map(normalize_tag_name, task_filter.tags))))
        query = query.order_by(_URGENCY_ORDER, _PRIORITY_ORDER, Task.id.desc()).limit(task_filter.limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def get_open_tasks(self) -> list[Task]:
        result = await self._session.execute(
            select(Task)
            .options(selectinload(Task.tags))
            .where(Task.deleted_at.is_(None), Task.status.not_in(["DONE", "CANCELLED"]))
        )
        return list(result.scalars().all())

    async def get_completed_one_offs(self, limit: int, offset: int) -> list[Task]:
        result = await self._session.execute(
            select(Task)
            .options(selectinload(Task.tags))
            .where(
                Task.deleted_at.is_(None),
                Task.status.in_(["DONE", "CANCELLED"]),
                Task.recurrence_rule.is_(None),
            )
            .order_by(Task.completed_at.desc().nulls_last(), Task.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def get_distinct_tags(self) -> list[str]:
        result = await self._session.execute(
            select(Tag.name)
            .join(tasks_tags, tasks_tags.c.tag_id == Tag.id)
            .join(Task, Task.id == tasks_tags.c.task_id)
            .where(Task.deleted_at.is_(None))
            .distinct()
            .order_by(Tag.name)
        )
        return list(result.scalars().all())

    async def _resolve_tags(self, tag_names: list[str], provider_id: str) -> list[Tag]:
        tags = []
        for name in map(normalize_tag_name, tag_names):
            result = await self._session.execute(
                select(Tag).where(Tag.provider_id == provider_id, Tag.name == name)
            )
            tag = result.scalars().first()
            if tag is None:
                tag = Tag(provider_id=provider_id, name=name)
                self._session.add(tag)
            tags.append(tag)
        return tags

    async def create_task(self, task_create: TaskCreate, provider_id: str) -> Task:
        task = Task(**task_create.model_dump(exclude=_TASK_EXCLUDE), provider_id=provider_id)
        task.tags = await self._resolve_tags(task_create.tags, provider_id)
        self._session.add(task)
        await self._session.commit()
        result = await self._session.execute(
            select(Task).options(selectinload(Task.tags)).where(Task.id == task.id)
        )
        return result.scalars().one()

    async def update_task(self, task_id: int, task_update: TaskUpdate) -> Task | None:
        task = await self.get_task(task_id)
        if task is None:
            return None

        update_data = task_update.model_dump(exclude_unset=True)
        if "tags" in update_data:
            task.tags = await self._resolve_tags(update_data.pop("tags"), task.provider_id)

        for field, value in update_data.items():
            setattr(task, field, value)

        await self._session.commit()
        result = await self._session.execute(
            select(Task).options(selectinload(Task.tags)).where(Task.id == task_id)
        )
        return result.scalars().one()

    async def complete_task(self, task_id: int, completed_on: date | None = None) -> Task | None:
        task = await self.get_task(task_id)
        if task is None:
            return None

        # completed_at is set by Task._sync_completed_at (SQLAlchemy @validates on
        # status), so this stays in sync with any other path that closes a task too.
        task.status = "DONE"
        if completed_on is not None:
            # Backdated completion: noon local time keeps the timestamp on the intended
            # calendar day whatever the UTC offset.
            task.completed_at = datetime.combine(completed_on, time(12, 0)).astimezone()

        await self._session.commit()
        result = await self._session.execute(
            select(Task).options(selectinload(Task.tags)).where(Task.id == task_id)
        )
        return result.scalars().one()

    async def delete_task(self, task_id: int) -> None:
        await self._session.execute(
            update(Task)
            .where(Task.id == task_id)
            .values(deleted_at=datetime.now(timezone.utc))
        )
        await self._session.commit()

    async def get_completed_task_ids_for_date(self, task_ids: list[int], for_date: date) -> set[int]:
        if not task_ids:
            return set()
        result = await self._session.execute(
            select(TaskCompletion.task_id).where(
                TaskCompletion.task_id.in_(task_ids),
                TaskCompletion.occurrence_date == for_date,
                TaskCompletion.status == "DONE",
            )
        )
        return set(result.scalars().all())

    async def get_completion(self, task_id: int, occurrence_date: date) -> TaskCompletion | None:
        result = await self._session.execute(
            select(TaskCompletion).where(
                TaskCompletion.task_id == task_id,
                TaskCompletion.occurrence_date == occurrence_date,
            )
        )
        return result.scalars().first()

    async def get_all_completions_since(self, since: date) -> list[TaskCompletion]:
        result = await self._session.execute(
            select(TaskCompletion)
            .where(TaskCompletion.occurrence_date >= since)
            .order_by(TaskCompletion.occurrence_date.asc())
        )
        return list(result.scalars().all())

    async def get_completions_by_task(self, task_ids: list[int]) -> dict[int, list[date]]:
        if not task_ids:
            return {}
        result = await self._session.execute(
            select(TaskCompletion.task_id, TaskCompletion.occurrence_date)
            .where(TaskCompletion.task_id.in_(task_ids))
            .order_by(TaskCompletion.occurrence_date.desc())
        )
        completions: dict[int, list[date]] = {tid: [] for tid in task_ids}
        for task_id, occ_date in result.all():
            completions[task_id].append(occ_date)
        return completions

    async def get_skipped_dates(self, task_ids: list[int]) -> dict[int, set[date]]:
        if not task_ids:
            return {}
        result = await self._session.execute(
            select(TaskCompletion.task_id, TaskCompletion.occurrence_date)
            .where(TaskCompletion.task_id.in_(task_ids), TaskCompletion.status == "SKIPPED")
        )
        skipped: dict[int, set[date]] = {}
        for task_id, occ_date in result.all():
            skipped.setdefault(task_id, set()).add(occ_date)
        return skipped

    async def get_last_completed_at(self, task_ids: list[int]) -> dict[int, datetime]:
        if not task_ids:
            return {}
        result = await self._session.execute(
            select(TaskCompletion.task_id, func.max(TaskCompletion.completed_at))
            .where(TaskCompletion.task_id.in_(task_ids))
            .group_by(TaskCompletion.task_id)
        )
        return dict(result.all())

    async def get_task_completions(self, task_id: int) -> list[TaskCompletion]:
        result = await self._session.execute(
            select(TaskCompletion)
            .where(TaskCompletion.task_id == task_id)
            .order_by(TaskCompletion.occurrence_date.desc())
        )
        return list(result.scalars().all())

    async def get_tasks_completed_on(self, for_date: date) -> list[Task]:
        # completed_at-scoped, not id-ordered/limited like get_tasks(status="DONE") --
        # a task done today can be arbitrarily old, so id-desc + limit would miss it.
        start = datetime.combine(for_date, time.min, tzinfo=local_timezone())
        end = datetime.combine(for_date + timedelta(days=1), time.min, tzinfo=local_timezone())
        result = await self._session.execute(
            select(Task)
            .options(selectinload(Task.tags))
            .where(
                Task.completed_at >= start,
                Task.completed_at < end,
                Task.status == "DONE",
                Task.deleted_at.is_(None),
            )
        )
        return list(result.scalars().all())

    async def get_tasks_cancelled_on(self, for_date: date) -> list[Task]:
        """One-off tasks marked "won't do" on that day."""
        start = datetime.combine(for_date, time.min, tzinfo=local_timezone())
        end = datetime.combine(for_date + timedelta(days=1), time.min, tzinfo=local_timezone())
        result = await self._session.execute(
            select(Task)
            .options(selectinload(Task.tags))
            .where(
                Task.completed_at >= start,
                Task.completed_at < end,
                Task.status == "CANCELLED",
                Task.recurrence_rule.is_(None),
                Task.deleted_at.is_(None),
            )
        )
        return list(result.scalars().all())

    async def get_task_completion(self, task_id: int, completion_id: int) -> TaskCompletion | None:
        result = await self._session.execute(
            select(TaskCompletion).where(
                TaskCompletion.id == completion_id,
                TaskCompletion.task_id == task_id,
            )
        )
        return result.scalars().first()

    async def update_completion(
        self,
        completion: TaskCompletion,
        occurrence_date: date | None,
        completed_on: date | None,
        status: CompletionStatus | None = None,
    ) -> TaskCompletion:
        if status is not None:
            completion.status = status
        if occurrence_date is not None:
            completion.occurrence_date = occurrence_date
        if completed_on is not None:
            completion.completed_at = datetime.combine(completed_on, time(12, 0)).astimezone()
        await self._session.commit()
        await self._session.refresh(completion)
        return completion

    async def delete_completion(self, completion: TaskCompletion) -> None:
        await self._session.delete(completion)
        await self._session.commit()

    async def complete_occurrence(
        self, task_id: int, occurrence_date: date, completed_on: date | None = None,
        status: CompletionStatus = "DONE",
    ) -> TaskCompletion:
        completion = TaskCompletion(task_id=task_id, occurrence_date=occurrence_date, status=status)
        if completed_on is not None:
            completion.completed_at = datetime.combine(completed_on, time(12, 0)).astimezone()
        self._session.add(completion)
        await self._session.commit()
        await self._session.refresh(completion)
        return completion
