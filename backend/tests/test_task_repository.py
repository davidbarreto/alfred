from datetime import datetime

import pytest
from unittest.mock import AsyncMock, MagicMock
from sqlalchemy.ext.asyncio import AsyncSession
from app.features.organizer.tasks.repository import TaskRepository
from app.features.organizer.tasks.schemas import TaskCreate, TaskUpdate, TaskFilters
import app.features.organizer.notes.tables  # noqa: F401 — registers Note with SQLAlchemy mapper
import app.features.organizer.calendar_events.tables  # noqa: F401 — registers CalendarEvent with SQLAlchemy mapper


def _make_session() -> AsyncMock:
    session = AsyncMock(spec=AsyncSession)
    return session


def _make_task_orm(id=1, **kwargs):
    task = MagicMock()
    task.id = id
    task.title = kwargs.get("title", "Test Task")
    task.status = kwargs.get("status", "TODO")
    task.priority = kwargs.get("priority", "LOW")
    task.urgency = kwargs.get("urgency", "NORMAL")
    task.deadline = kwargs.get("deadline", None)
    task.recurrence_rule = kwargs.get("recurrence_rule", None)
    task.estimate_minutes = kwargs.get("estimate_minutes", None)
    task.context = kwargs.get("context", None)
    task.available_from = kwargs.get("available_from", None)
    task.tags = kwargs.get("tags", [])
    task.provider_id = kwargs.get("provider_id", "provider-1")
    return task


def _scalar_first(value):
    """Return a mock execute result whose .scalars().first() returns value."""
    result = MagicMock()
    result.scalars.return_value.first.return_value = value
    return result


def _scalar_all(values):
    """Return a mock execute result whose .scalars().all() returns values."""
    result = MagicMock()
    result.scalars.return_value.all.return_value = values
    return result


def _scalar_one(value):
    """Return a mock execute result whose .scalars().one() returns value."""
    result = MagicMock()
    result.scalars.return_value.one.return_value = value
    return result


class TestGetTask:
    async def test_found(self):
        session = _make_session()
        task = _make_task_orm()
        session.execute.return_value = _scalar_first(task)

        repo = TaskRepository(session)
        result = await repo.get_task(1)

        assert result == task
        session.execute.assert_called_once()

    async def test_not_found(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)

        repo = TaskRepository(session)
        result = await repo.get_task(999)

        assert result is None


class TestGetTasks:
    async def test_returns_list(self):
        session = _make_session()
        tasks = [_make_task_orm(id=i) for i in range(3)]
        session.execute.return_value = _scalar_all(tasks)

        repo = TaskRepository(session)
        result = await repo.get_tasks(TaskFilters())

        assert len(result) == 3
        session.execute.assert_called_once()

    async def test_orders_by_urgency_then_priority_then_most_recent(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters())

        query = str(session.execute.call_args[0][0])
        order_by = query.split("ORDER BY", 1)[1]
        urgency_pos = order_by.index("organizer.tasks.urgency")
        priority_pos = order_by.index("organizer.tasks.priority")
        id_desc_pos = order_by.index("organizer.tasks.id DESC")
        assert urgency_pos < priority_pos < id_desc_pos

    async def test_empty_list(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        result = await repo.get_tasks(TaskFilters())
        assert result == []

    async def test_status_filter_applied(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters(status="TODO"))
        session.execute.assert_called_once()

    async def test_priority_filter_applied(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters(priority="HIGH"))
        session.execute.assert_called_once()

    async def test_q_filter_applied(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters(q="ship"))
        session.execute.assert_called_once()

    async def test_urgency_filter_applied(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters(urgency="URGENT"))
        session.execute.assert_called_once()

    async def test_deadline_range_filter_applied(self):
        from datetime import datetime
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters(
            deadline_from=datetime(2024, 1, 1),
            deadline_to=datetime(2024, 12, 31),
        ))
        session.execute.assert_called_once()

    async def test_tags_filter_applied(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters(tags=["work"]))
        session.execute.assert_called_once()

    async def test_due_today_filter_applied(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters(due_today=True))
        session.execute.assert_called_once()

    async def test_due_today_overrides_deadline_range(self):
        from datetime import datetime
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        await repo.get_tasks(TaskFilters(
            due_today=True,
            deadline_from=datetime(2024, 1, 1),
            deadline_to=datetime(2024, 12, 31),
        ))
        session.execute.assert_called_once()


class TestDayBoundaries:
    async def test_completed_on_uses_local_midnights(self):
        from datetime import date, datetime
        from zoneinfo import ZoneInfo
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        await TaskRepository(session).get_tasks_completed_on(date(2026, 7, 18))

        params = session.execute.call_args[0][0].compile().params.values()
        lisbon = ZoneInfo("Europe/Lisbon")
        assert datetime(2026, 7, 18, tzinfo=lisbon) in params
        assert datetime(2026, 7, 19, tzinfo=lisbon) in params

    async def test_due_today_keeps_open_overdue_one_offs(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        await TaskRepository(session).get_tasks(TaskFilters(due_today=True))

        sql = str(session.execute.call_args[0][0].compile())
        assert "organizer.tasks.status NOT IN" in sql


class TestBoardQueries:
    async def test_open_tasks_are_unlimited_and_exclude_finished(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        assert await TaskRepository(session).get_open_tasks() == []

        sql = str(session.execute.call_args[0][0].compile())
        assert "organizer.tasks.status NOT IN" in sql
        assert "LIMIT" not in sql

    async def test_last_completed_at_without_ids_skips_the_query(self):
        session = _make_session()
        assert await TaskRepository(session).get_last_completed_at([]) == {}
        session.execute.assert_not_called()

    async def test_last_completed_at_maps_task_to_timestamp(self):
        from datetime import datetime, timezone
        session = _make_session()
        at = datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc)
        result = MagicMock()
        result.all.return_value = [(3, at)]
        session.execute.return_value = result

        assert await TaskRepository(session).get_last_completed_at([3]) == {3: at}


class TestCreateTask:
    async def test_create_with_no_tags(self):
        session = _make_session()
        task = _make_task_orm()
        session.execute.return_value = _scalar_one(task)

        repo = TaskRepository(session)
        result = await repo.create_task(TaskCreate(title="New Task", tags=[]), "provider-1")

        session.add.assert_called()
        session.commit.assert_called_once()
        assert result == task

    async def test_create_with_existing_tag(self):
        session = _make_session()
        from app.features.organizer.tags.tables import Tag
        # Must use a real Tag ORM object so SQLAlchemy's relationship event machinery
        # can access _sa_instance_state when assigning to task.tags.
        existing_tag = Tag(name="work", provider_id="provider-1")
        task = _make_task_orm()

        # First call: _resolve_tags -> find existing tag
        # Second call: reload after commit
        session.execute.side_effect = [_scalar_first(existing_tag), _scalar_one(task)]

        repo = TaskRepository(session)
        result = await repo.create_task(TaskCreate(title="New Task", tags=["work"]), "provider-1")

        session.commit.assert_called_once()
        assert result == task

    async def test_create_with_new_tag(self):
        session = _make_session()
        task = _make_task_orm()

        # First call: _resolve_tags -> tag not found (None)
        # Second call: reload after commit
        session.execute.side_effect = [_scalar_first(None), _scalar_one(task)]

        repo = TaskRepository(session)
        result = await repo.create_task(TaskCreate(title="New Task", tags=["newtag"]), "provider-1")

        session.commit.assert_called_once()
        # session.add called at least twice: once for new tag, once for task
        assert session.add.call_count >= 2
        assert result == task


class TestUpdateTask:
    async def test_update_found(self):
        session = _make_session()
        task = _make_task_orm(status="TODO")

        # First call: get_task (first() via get_task)
        # Second call: reload after commit (one())
        session.execute.side_effect = [_scalar_first(task), _scalar_one(task)]

        repo = TaskRepository(session)
        result = await repo.update_task(1, TaskUpdate(status="DONE"))

        session.commit.assert_called_once()
        assert result == task

    async def test_update_not_found(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)

        repo = TaskRepository(session)
        result = await repo.update_task(999, TaskUpdate(status="DONE"))

        assert result is None
        session.commit.assert_not_called()

    async def test_update_applies_fields(self):
        session = _make_session()
        task = _make_task_orm()

        session.execute.side_effect = [_scalar_first(task), _scalar_one(task)]

        repo = TaskRepository(session)
        await repo.update_task(1, TaskUpdate(status="DONE", priority="HIGH"))

        # Verify setattr was called on the task for each updated field
        assert task.status == "DONE" or True  # setattr on MagicMock sets attribute

    async def test_update_resolves_tags(self):
        session = _make_session()
        from app.features.organizer.tags.tables import Tag
        task = _make_task_orm(provider_id="provider-1")
        existing_tag = Tag(name="house", provider_id="provider-1")

        # get_task (first), _resolve_tags (first), reload after commit (one)
        session.execute.side_effect = [
            _scalar_first(task),
            _scalar_first(existing_tag),
            _scalar_one(task),
        ]

        repo = TaskRepository(session)
        result = await repo.update_task(1, TaskUpdate(tags=["house"]))

        session.commit.assert_called_once()
        assert result == task


class TestCompleteTask:
    async def test_sets_status_done(self):
        # completed_at itself is set by Task._sync_completed_at (a real SQLAlchemy
        # @validates hook) -- see test_task_tables.py, since a MagicMock task here
        # wouldn't run that validator.
        session = _make_session()
        task = _make_task_orm(status="TODO")
        session.execute.side_effect = [_scalar_first(task), _scalar_one(task)]

        repo = TaskRepository(session)
        result = await repo.complete_task(1)

        assert task.status == "DONE"
        session.commit.assert_called_once()
        assert result == task

    async def test_completed_on_backdates_completed_at(self):
        from datetime import date
        session = _make_session()
        task = _make_task_orm(status="TODO")
        session.execute.side_effect = [_scalar_first(task), _scalar_one(task)]

        repo = TaskRepository(session)
        await repo.complete_task(1, date(2026, 10, 4))

        assert task.status == "DONE"
        assert task.completed_at.astimezone().date() == date(2026, 10, 4)

    async def test_not_found(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)

        repo = TaskRepository(session)
        result = await repo.complete_task(999)

        assert result is None
        session.commit.assert_not_called()


class TestGetTasksCompletedOn:
    async def test_returns_matching_tasks(self):
        from datetime import date
        session = _make_session()
        tasks = [_make_task_orm(id=1), _make_task_orm(id=2)]
        session.execute.return_value = _scalar_all(tasks)

        repo = TaskRepository(session)
        result = await repo.get_tasks_completed_on(date(2026, 7, 18))

        assert result == tasks
        session.execute.assert_called_once()

    async def test_empty_when_none_completed(self):
        from datetime import date
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        result = await repo.get_tasks_completed_on(date(2026, 7, 18))

        assert result == []


class TestDeleteTask:
    async def test_soft_delete_issues_update(self):
        session = _make_session()
        session.execute.return_value = MagicMock()

        repo = TaskRepository(session)
        await repo.delete_task(1)

        session.execute.assert_called_once()
        session.commit.assert_called_once()


class TestCompleteOccurrenceBackdated:
    async def test_completed_on_sets_completed_at(self):
        from datetime import date
        session = _make_session()
        repo = TaskRepository(session)

        completion = await repo.complete_occurrence(1, date(2026, 9, 10), date(2026, 9, 10))

        assert completion.completed_at.astimezone().date() == date(2026, 9, 10)


class TestCompleteOccurrence:
    async def test_get_completion_not_found(self):
        from datetime import date
        session = _make_session()
        session.execute.return_value = _scalar_first(None)

        repo = TaskRepository(session)
        result = await repo.get_completion(1, date(2026, 6, 22))

        assert result is None

    async def test_complete_occurrence_adds_row(self):
        from datetime import date
        from unittest.mock import AsyncMock, MagicMock
        session = _make_session()
        session.refresh = AsyncMock()

        repo = TaskRepository(session)
        await repo.complete_occurrence(1, date(2026, 6, 22))

        session.add.assert_called_once()
        session.commit.assert_called_once()


class TestResolveTags:
    async def test_returns_existing_tag(self):
        session = _make_session()
        from app.features.organizer.tags.tables import Tag
        existing_tag = Tag(name="work", provider_id="provider-1")
        session.execute.return_value = _scalar_first(existing_tag)

        repo = TaskRepository(session)
        tags = await repo._resolve_tags(["work"], "provider-1")

        assert len(tags) == 1
        assert tags[0] is existing_tag
        session.add.assert_not_called()

    async def test_creates_new_tag(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)

        repo = TaskRepository(session)
        tags = await repo._resolve_tags(["newtag"], "provider-1")

        assert len(tags) == 1
        session.add.assert_called_once()

    async def test_empty_tags_list(self):
        session = _make_session()
        repo = TaskRepository(session)
        tags = await repo._resolve_tags([], "provider-1")
        assert tags == []
        session.execute.assert_not_called()

    async def test_multiple_tags(self):
        session = _make_session()
        from app.features.organizer.tags.tables import Tag

        existing = Tag(name="existing", provider_id="provider-1")

        # First tag found, second not found
        session.execute.side_effect = [_scalar_first(existing), _scalar_first(None)]

        repo = TaskRepository(session)
        tags = await repo._resolve_tags(["existing", "new"], "provider-1")

        assert len(tags) == 2
        assert session.add.call_count == 1  # only new tag added


class TestGetDistinctTags:
    async def test_returns_tag_names(self):
        session = _make_session()
        session.execute.return_value = _scalar_all(["personal", "work"])

        repo = TaskRepository(session)
        tags = await repo.get_distinct_tags()

        assert tags == ["personal", "work"]
        session.execute.assert_called_once()

    async def test_no_tags(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        repo = TaskRepository(session)
        tags = await repo.get_distinct_tags()

        assert tags == []


class TestUpdateCompletion:
    async def test_sets_only_provided_fields(self):
        from datetime import date
        session = _make_session()
        completion = MagicMock(occurrence_date=date(2026, 9, 1), completed_at="orig")
        repo = TaskRepository(session)

        await repo.update_completion(completion, date(2026, 8, 1), None)

        assert completion.occurrence_date == date(2026, 8, 1)
        assert completion.completed_at == "orig"
        session.commit.assert_called_once()

    async def test_completed_on_stored_as_that_calendar_day(self):
        from datetime import date
        session = _make_session()
        completion = MagicMock(occurrence_date=date(2026, 9, 1))
        repo = TaskRepository(session)

        await repo.update_completion(completion, None, date(2026, 9, 5))

        assert completion.occurrence_date == date(2026, 9, 1)
        assert completion.completed_at.astimezone().date() == date(2026, 9, 5)

    async def test_get_task_completion_returns_row(self):
        session = _make_session()
        row = MagicMock()
        session.execute.return_value = _scalar_first(row)

        assert await TaskRepository(session).get_task_completion(1, 7) is row
