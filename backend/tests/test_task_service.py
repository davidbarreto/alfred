import pytest
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from app.features.organizer.tasks.service import TaskService
from app.features.organizer.tasks.recurrence import (
    compute_streak,
    is_done_in_cycle,
    is_due_today,
    is_pending_today,
    missed_count,
    next_deadline,
    previous_deadline,
    parse_byday as _parse_byday,
)
from app.shared.utils.timezone import local_today
from app.features.organizer.tasks.schemas import TaskCompletionRead, TaskCreate, TaskUpdate, TaskFilters, TaskRead


def _make_task_read(**kwargs):
    defaults = dict(
        id=1, title="Test Task", status="TODO",
        priority="LOW", urgency="NORMAL", tags=[],
        deadline=None, recurrence_rule=None, is_done_today=False,
    )
    defaults.update(kwargs)
    return TaskRead(**defaults)


def _make_task_orm(**kwargs):
    task = MagicMock()
    task.id = kwargs.get("id", 1)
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
    task.is_done_in_cycle = False
    return task


@pytest.fixture
def mock_provider():
    return AsyncMock()


@pytest.fixture
def mock_session():
    return AsyncMock()


@pytest.fixture
def mock_embedding_service():
    svc = AsyncMock()
    svc.embed = AsyncMock()
    svc.embed_background = MagicMock()
    svc.delete_by_source = AsyncMock()
    return svc


@pytest.fixture
def service(mock_provider, mock_session):
    svc = TaskService(provider=mock_provider, session=mock_session)
    svc._repo = AsyncMock()
    svc._repo.get_skipped_dates.return_value = {}
    return svc


@pytest.fixture
def service_with_embeddings(mock_provider, mock_session, mock_embedding_service):
    svc = TaskService(provider=mock_provider, session=mock_session, embedding_service=mock_embedding_service)
    svc._repo = AsyncMock()
    svc._repo.get_skipped_dates.return_value = {}
    return svc


class TestGetTask:
    async def test_returns_task_read_when_found(self, service):
        task_orm = _make_task_orm()
        service._repo.get_task.return_value = task_orm

        result = await service.get_task(1)

        service._repo.get_task.assert_called_once_with(1)
        assert result is not None
        assert result.id == 1

    async def test_returns_none_when_not_found(self, service):
        service._repo.get_task.return_value = None

        result = await service.get_task(999)
        assert result is None

    async def test_returns_task_read_type(self, service):
        service._repo.get_task.return_value = _make_task_orm()
        result = await service.get_task(1)
        assert isinstance(result, TaskRead)

    async def test_computes_is_done_in_cycle_for_recurring(self, service):
        today = date.today()
        task_orm = _make_task_orm(recurrence_rule="FREQ=MONTHLY")
        service._repo.get_task.return_value = task_orm
        service._repo.get_completed_task_ids_for_date.return_value = set()
        service._repo.get_completions_by_task.return_value = {1: [today.replace(day=1)]}

        result = await service.get_task(1)

        assert result.is_done_in_cycle is True


class TestGetTasks:
    async def test_returns_list_of_task_reads(self, service):
        service._repo.get_tasks.return_value = [_make_task_orm(id=i) for i in range(3)]

        result = await service.get_tasks(TaskFilters())

        assert len(result) == 3
        assert all(isinstance(t, TaskRead) for t in result)

    async def test_empty_list(self, service):
        service._repo.get_tasks.return_value = []
        result = await service.get_tasks(TaskFilters())
        assert result == []

    async def test_passes_filters_to_repo(self, service):
        service._repo.get_tasks.return_value = []
        filters = TaskFilters(status="TODO", priority="HIGH")
        await service.get_tasks(filters)
        service._repo.get_tasks.assert_called_once_with(filters)

    async def test_computes_is_done_in_cycle_for_recurring(self, service):
        today = date.today()
        task_orm = _make_task_orm(id=1, recurrence_rule="FREQ=MONTHLY")
        service._repo.get_tasks.return_value = [task_orm]
        service._repo.get_completed_task_ids_for_date.return_value = set()
        service._repo.get_completions_by_task.return_value = {1: [today.replace(day=1)]}

        result = await service.get_tasks(TaskFilters())

        assert result[0].is_done_in_cycle is True

    async def test_done_tasks_sort_after_pending_ones_keeping_repo_order(self, service):
        today = date.today()
        service._repo.get_tasks.return_value = [
            _make_task_orm(id=1, recurrence_rule="FREQ=MONTHLY"),
            _make_task_orm(id=2, status="DONE"),
            _make_task_orm(id=3),
            _make_task_orm(id=4, recurrence_rule="FREQ=DAILY"),
            _make_task_orm(id=5),
        ]
        service._repo.get_completed_task_ids_for_date.return_value = {4}
        service._repo.get_completions_by_task.return_value = {1: [today.replace(day=1)], 4: [today]}

        result = await service.get_tasks(TaskFilters(status="ALL"))

        assert [t.id for t in result] == [3, 5, 1, 2, 4]

class TestGetBoard:
    async def test_groups_open_and_done_today_tasks(self, service):
        daily = _make_task_orm(id=1, recurrence_rule="RRULE:FREQ=DAILY")
        undated = _make_task_orm(id=2)
        finished = _make_task_orm(id=3, status="DONE")
        finished.completed_at = datetime.now().astimezone()
        today = local_today()
        service._repo.get_open_tasks = AsyncMock(return_value=[daily, undated])
        service._repo.get_tasks_completed_on = AsyncMock(return_value=[finished])
        service._repo.get_completed_task_ids_for_date = AsyncMock(return_value={1})
        service._repo.get_completions_by_task = AsyncMock(return_value={1: [today]})
        service._repo.get_last_completed_at = AsyncMock(return_value={1: datetime.now().astimezone()})

        board = await service.get_board()

        assert sorted(t.id for t in board.done) == [1, 3]
        assert [t.id for t in board.no_date] == [2]
        done_daily = next(t for t in board.done if t.id == 1)
        assert (done_daily.total_completions, done_daily.streak, done_daily.last_done_on) == (1, 1, today)
        service._repo.get_tasks_completed_on.assert_awaited_once_with(today)

    async def test_open_task_completed_on_the_day_is_not_listed_twice(self, service):
        reopened = _make_task_orm(id=4)
        service._repo.get_open_tasks = AsyncMock(return_value=[reopened])
        service._repo.get_tasks_completed_on = AsyncMock(return_value=[reopened])

        board = await service.get_board()

        assert [t.id for t in board.no_date] == [4]
        assert board.done == []


class TestCreateTask:
    async def test_calls_provider_create(self, service, mock_provider):
        task_create = TaskCreate(title="New Task")
        mock_provider.create.return_value = {"id": "provider-abc"}
        service._repo.create_task.return_value = _make_task_orm(title="New Task")

        await service.create_task(task_create)

        mock_provider.create.assert_called_once()

    async def test_calls_repo_create_with_provider_id(self, service, mock_provider):
        task_create = TaskCreate(title="New Task")
        mock_provider.create.return_value = {"id": "provider-xyz"}
        service._repo.create_task.return_value = _make_task_orm()

        await service.create_task(task_create)

        service._repo.create_task.assert_called_once_with(task_create, "provider-xyz")

    async def test_returns_task_read(self, service, mock_provider):
        mock_provider.create.return_value = {"id": "provider-1"}
        service._repo.create_task.return_value = _make_task_orm()

        result = await service.create_task(TaskCreate(title="Test"))
        assert isinstance(result, TaskRead)


class TestUpdateTask:
    async def test_returns_updated_task(self, service):
        service._repo.update_task.return_value = _make_task_orm(status="DONE")
        task_update = TaskUpdate(status="DONE")

        result = await service.update_task(1, task_update)

        service._repo.update_task.assert_called_once_with(1, task_update)
        assert isinstance(result, TaskRead)

    async def test_returns_none_when_not_found(self, service):
        service._repo.get_task.return_value = None
        result = await service.update_task(999, TaskUpdate(status="DONE"))
        assert result is None

    async def test_resets_urgency_when_deadline_changes_without_explicit_urgency(self, service):
        service._repo.get_task.return_value = _make_task_orm(urgency="URGENT")
        service._repo.update_task.return_value = _make_task_orm(urgency="NORMAL")

        await service.update_task(1, TaskUpdate(deadline=datetime(2026, 12, 1)))

        called_update = service._repo.update_task.call_args.args[1]
        assert called_update.urgency == "NORMAL"

    async def test_keeps_explicit_urgency_when_deadline_changes(self, service):
        service._repo.get_task.return_value = _make_task_orm(urgency="URGENT")
        service._repo.update_task.return_value = _make_task_orm(urgency="URGENT")

        await service.update_task(1, TaskUpdate(deadline=datetime(2026, 12, 1), urgency="URGENT"))

        called_update = service._repo.update_task.call_args.args[1]
        assert called_update.urgency == "URGENT"

    async def test_does_not_touch_urgency_when_deadline_unchanged(self, service):
        service._repo.get_task.return_value = _make_task_orm(urgency="URGENT")
        service._repo.update_task.return_value = _make_task_orm(urgency="URGENT")

        await service.update_task(1, TaskUpdate(title="Renamed"))

        called_update = service._repo.update_task.call_args.args[1]
        assert "urgency" not in called_update.model_dump(exclude_unset=True)


class TestDeleteTask:
    async def test_calls_delete_when_found(self, service):
        service._repo.get_task.return_value = _make_task_orm()

        await service.delete_task(1)

        service._repo.delete_task.assert_called_once_with(1)

    async def test_does_not_call_delete_when_not_found(self, service):
        service._repo.get_task.return_value = None

        await service.delete_task(999)

        service._repo.delete_task.assert_not_called()


class TestTaskEmbedding:
    async def test_embed_called_on_create(self, service_with_embeddings, mock_provider, mock_embedding_service):
        mock_provider.create.return_value = {"id": "provider-1"}
        service_with_embeddings._repo.create_task.return_value = _make_task_orm(id=7, title="Buy milk")

        await service_with_embeddings.create_task(TaskCreate(title="Buy milk"))

        mock_embedding_service.embed_background.assert_called_once()
        call_arg = mock_embedding_service.embed_background.call_args[0][0]
        assert call_arg.source_type == "task"
        assert call_arg.source_id == 7
        assert call_arg.content == "Buy milk"

    async def test_embed_not_called_without_embedding_service(self, service, mock_provider):
        mock_provider.create.return_value = {"id": "provider-1"}
        service._repo.create_task.return_value = _make_task_orm()

        await service.create_task(TaskCreate(title="Test"))

        assert service._embedding_service is None

    async def test_embed_called_on_title_update(self, service_with_embeddings, mock_embedding_service):
        service_with_embeddings._repo.get_task.return_value = _make_task_orm()
        service_with_embeddings._repo.update_task.return_value = _make_task_orm(title="New title")

        await service_with_embeddings.update_task(1, TaskUpdate(title="New title"))

        mock_embedding_service.embed_background.assert_called_once()

    async def test_embed_not_called_on_non_title_update(self, service_with_embeddings, mock_embedding_service):
        service_with_embeddings._repo.get_task.return_value = _make_task_orm()
        service_with_embeddings._repo.update_task.return_value = _make_task_orm(status="DONE")

        await service_with_embeddings.update_task(1, TaskUpdate(status="DONE"))

        mock_embedding_service.embed_background.assert_not_called()

    async def test_delete_by_source_called_on_delete(self, service_with_embeddings, mock_provider, mock_embedding_service):
        service_with_embeddings._repo.get_task.return_value = _make_task_orm(id=4)

        await service_with_embeddings.delete_task(4)

        mock_embedding_service.delete_by_source.assert_called_once_with("task", 4)

    async def test_create_does_not_use_the_blocking_embed_call(self, service_with_embeddings, mock_provider, mock_embedding_service):
        mock_provider.create.return_value = {"id": "provider-1"}
        service_with_embeddings._repo.create_task.return_value = _make_task_orm()

        result = await service_with_embeddings.create_task(TaskCreate(title="Test"))

        assert isinstance(result, TaskRead)
        mock_embedding_service.embed.assert_not_called()


class TestCompleteTaskBackdated:
    async def test_non_recurring_passes_date_to_repo(self, service):
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule=None)
        service._repo.complete_task.return_value = _make_task_orm(status="DONE")
        yesterday = date.today() - timedelta(days=1)

        await service.complete_task(1, yesterday)

        service._repo.complete_task.assert_called_once_with(1, yesterday)

    async def test_recurring_backdate_records_completion_on_occurrence_date(self, service):
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule="FREQ=MONTHLY")
        service._repo.get_completion.return_value = None
        service._repo.complete_occurrence.return_value = MagicMock(
            id=1, task_id=1, occurrence_date=date(2026, 9, 10), completed_at=datetime.now(), status="DONE"
        )

        await service.complete_task(1, date(2026, 9, 10), backdate=True)

        service._repo.complete_occurrence.assert_called_once_with(1, date(2026, 9, 10), date(2026, 9, 10), "DONE")

    @pytest.mark.parametrize("rule", [None, "FREQ=DAILY"])
    async def test_future_date_is_rejected(self, service, rule):
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule=rule)

        with pytest.raises(ValueError, match="future"):
            await service.complete_task(1, date.today() + timedelta(days=1))

        service._repo.complete_task.assert_not_called()
        service._repo.complete_occurrence.assert_not_called()


class TestCompleteTask:
    async def test_non_recurring_sets_status_done(self, service):
        task_orm = _make_task_orm(recurrence_rule=None)
        service._repo.get_task.return_value = task_orm
        service._repo.complete_task.return_value = _make_task_orm(status="DONE")

        result = await service.complete_task(1)

        service._repo.complete_task.assert_called_once_with(1)
        assert isinstance(result, TaskRead)
        assert result.status == "DONE"

    async def test_recurring_inserts_completion_row(self, service):
        task_orm = _make_task_orm(recurrence_rule="FREQ=DAILY")
        service._repo.get_task.return_value = task_orm
        service._repo.get_completion.return_value = None

        completion = MagicMock()
        completion.id = 10
        completion.task_id = 1
        completion.occurrence_date = date(2026, 6, 22)
        completion.completed_at = MagicMock()
        completion.status = "DONE"
        service._repo.complete_occurrence.return_value = completion

        result = await service.complete_task(1, date(2026, 6, 22))

        service._repo.complete_occurrence.assert_called_once_with(1, date(2026, 6, 22), None, "DONE")
        assert isinstance(result, TaskCompletionRead)

    async def test_recurring_defaults_to_today(self, service):
        task_orm = _make_task_orm(recurrence_rule="FREQ=WEEKLY")
        service._repo.get_task.return_value = task_orm
        service._repo.get_completion.return_value = None
        service._repo.complete_occurrence.return_value = MagicMock(
            id=1, task_id=1, occurrence_date=date.today(), completed_at=MagicMock(), status="DONE"
        )

        await service.complete_task(1)

        service._repo.complete_occurrence.assert_called_once_with(1, date.today(), None, "DONE")

    async def test_recurring_idempotent_when_already_done(self, service):
        task_orm = _make_task_orm(recurrence_rule="FREQ=DAILY")
        service._repo.get_task.return_value = task_orm
        existing = MagicMock(id=5, task_id=1, occurrence_date=date(2026, 6, 22), completed_at=MagicMock(), status="DONE")
        service._repo.get_completion.return_value = existing

        result = await service.complete_task(1, date(2026, 6, 22))

        service._repo.complete_occurrence.assert_not_called()
        assert isinstance(result, TaskCompletionRead)

    async def test_returns_none_when_task_not_found(self, service):
        service._repo.get_task.return_value = None
        result = await service.complete_task(999)
        assert result is None

    async def test_non_recurring_resets_urgency_when_urgent(self, service):
        task_orm = _make_task_orm(recurrence_rule=None, urgency="URGENT")
        service._repo.get_task.return_value = task_orm
        service._repo.complete_task.return_value = _make_task_orm(status="DONE", urgency="URGENT")
        service._repo.update_task.return_value = _make_task_orm(status="DONE", urgency="NORMAL")

        result = await service.complete_task(1)

        service._repo.update_task.assert_called_once_with(1, TaskUpdate(urgency="NORMAL"))
        assert result.urgency == "NORMAL"

    async def test_non_recurring_does_not_reset_when_already_normal(self, service):
        task_orm = _make_task_orm(recurrence_rule=None, urgency="NORMAL")
        service._repo.get_task.return_value = task_orm
        service._repo.complete_task.return_value = _make_task_orm(status="DONE", urgency="NORMAL")

        await service.complete_task(1)

        service._repo.update_task.assert_not_called()

    async def test_recurring_resets_urgency_on_occurrence_completion(self, service):
        task_orm = _make_task_orm(recurrence_rule="FREQ=DAILY", urgency="URGENT")
        service._repo.get_task.return_value = task_orm
        service._repo.get_completion.return_value = None
        service._repo.complete_occurrence.return_value = MagicMock(
            id=1, task_id=1, occurrence_date=date.today(), completed_at=MagicMock(), status="DONE"
        )

        await service.complete_task(1)

        service._repo.update_task.assert_called_once_with(1, TaskUpdate(urgency="NORMAL"))


class TestCompleteMarksPlanBlock:
    @pytest.fixture
    def plans(self, service):
        service._saved_plans = AsyncMock()
        return service._saved_plans

    async def test_one_off_completion_marks_todays_block(self, service, plans):
        service._repo.get_task.return_value = _make_task_orm(id=7)
        service._repo.complete_task.return_value = _make_task_orm(id=7, status="DONE")

        await service.complete_task(7)

        kind, ref_id, on_date, at = plans.mark_done_by_ref.call_args.args
        assert (kind, ref_id) == ("task", 7) and on_date == local_today() and at.tzinfo is not None

    async def test_recurring_completion_marks_the_occurrence_day(self, service, plans):
        service._repo.get_task.return_value = _make_task_orm(id=7, recurrence_rule="FREQ=DAILY")
        service._repo.get_completion.return_value = None
        service._repo.complete_occurrence.return_value = MagicMock(
            id=1, task_id=7, occurrence_date=date(2026, 6, 22), completed_at=MagicMock(), status="DONE"
        )

        await service.complete_task(7, date(2026, 6, 22))

        assert plans.mark_done_by_ref.call_args.args[:3] == ("task", 7, date(2026, 6, 22))

    async def test_an_occurrence_already_done_marks_nothing(self, service, plans):
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule="FREQ=DAILY")
        service._repo.get_completion.return_value = MagicMock(
            id=5, task_id=1, occurrence_date=date(2026, 6, 22), completed_at=MagicMock(), status="DONE"
        )

        await service.complete_task(1, date(2026, 6, 22))

        plans.mark_done_by_ref.assert_not_awaited()

    async def test_a_marking_failure_does_not_fail_the_completion(self, service, plans):
        service._repo.get_task.return_value = _make_task_orm()
        service._repo.complete_task.return_value = _make_task_orm(status="DONE")
        plans.mark_done_by_ref.side_effect = RuntimeError("db gone")

        assert (await service.complete_task(1)).status == "DONE"


class TestCompleteRecurringDeadline:
    async def _complete(self, service, deadline, rule, occ):
        service._repo.get_task.side_effect = [
            _make_task_orm(recurrence_rule=rule, deadline=deadline),
            _make_task_orm(recurrence_rule=rule, deadline=deadline),
        ]
        service._repo.get_completion.return_value = None
        service._repo.complete_occurrence.return_value = MagicMock(
            id=1, task_id=1, occurrence_date=occ, completed_at=MagicMock(), status="DONE"
        )
        service._repo.update_task.return_value = _make_task_orm(recurrence_rule=rule)
        await service.complete_task(1, occ)

    async def test_advances_stale_monthly_deadline_to_next_cycle(self, service, mock_provider):
        await self._complete(service, datetime(2026, 8, 8, 3, 57, 44), "FREQ=MONTHLY", date(2026, 10, 5))

        service._repo.update_task.assert_called_once_with(1, TaskUpdate(deadline=datetime(2026, 11, 8, 3, 57, 44)))
        mock_provider.update.assert_called_once()

    async def test_yearly_moves_available_from_with_the_deadline(self, service):
        rule = "FREQ=YEARLY;INTERVAL=2"
        task = _make_task_orm(
            recurrence_rule=rule, deadline=datetime(2026, 5, 10), available_from=datetime(2026, 3, 25)
        )
        service._repo.get_task.side_effect = [task, task]
        service._repo.get_completion.return_value = None
        service._repo.complete_occurrence.return_value = MagicMock(
            id=1, task_id=1, occurrence_date=date(2026, 4, 20), completed_at=MagicMock(), status="DONE"
        )
        service._repo.update_task.return_value = _make_task_orm(recurrence_rule=rule)

        await service.complete_task(1, date(2026, 4, 20))

        service._repo.update_task.assert_called_once_with(
            1, TaskUpdate(deadline=datetime(2028, 5, 10), available_from=datetime(2028, 3, 25))
        )

    async def test_task_without_deadline_is_left_alone(self, service):
        await self._complete(service, None, "FREQ=DAILY", date(2026, 10, 5))

        service._repo.update_task.assert_not_called()


class TestNextDeadline:
    @pytest.mark.parametrize("deadline,rule,done,expected", [
        (datetime(2026, 8, 8, 3, 0), "FREQ=MONTHLY", date(2026, 10, 5), datetime(2026, 11, 8, 3, 0)),
        (datetime(2026, 10, 8, 3, 0), "FREQ=MONTHLY", date(2026, 10, 9), datetime(2026, 11, 8, 3, 0)),
        (datetime(2026, 1, 31, 9, 0), "FREQ=MONTHLY", date(2026, 2, 3), datetime(2026, 3, 31, 9, 0)),
        (datetime(2026, 8, 15, 9, 0), "FREQ=MONTHLY;INTERVAL=3", date(2026, 8, 15), datetime(2026, 11, 15, 9, 0)),
        (datetime(2026, 10, 20, 9, 0), "FREQ=DAILY", date(2026, 10, 20), datetime(2026, 10, 21, 9, 0)),
        (datetime(2026, 10, 1, 9, 0), "FREQ=DAILY", date(2026, 10, 20), datetime(2026, 10, 21, 9, 0)),
        (datetime(2026, 10, 19, 9, 0), "FREQ=WEEKLY", date(2026, 10, 21), datetime(2026, 10, 26, 9, 0)),
        (datetime(2026, 10, 23, 9, 0), "FREQ=WEEKLY;BYDAY=FR", date(2026, 10, 23), datetime(2026, 10, 30, 9, 0)),
        (datetime(2026, 10, 19, 9, 0), "FREQ=WEEKLY;BYDAY=MO,TH", date(2026, 10, 19), datetime(2026, 10, 22, 9, 0)),
        (datetime(2027, 5, 25, 0, 0), "FREQ=YEARLY", date(2027, 5, 20), datetime(2028, 5, 25, 0, 0)),
        (datetime(2027, 5, 25, 0, 0), "FREQ=YEARLY", date(2027, 6, 3), datetime(2028, 5, 25, 0, 0)),
        (datetime(2027, 5, 25, 0, 0), "FREQ=YEARLY;INTERVAL=2", date(2027, 5, 20), datetime(2029, 5, 25, 0, 0)),
        (datetime(2028, 2, 29, 9, 0), "FREQ=YEARLY", date(2028, 2, 29), datetime(2029, 2, 28, 9, 0)),
        (datetime(2027, 4, 4, 9, 0), "FREQ=MONTHLY;INTERVAL=4", date(2027, 3, 28), datetime(2027, 8, 4, 9, 0)),
    ])
    def test_steps_to_the_cycle_after_the_completed_one(self, deadline, rule, done, expected):
        assert next_deadline(deadline, rule, done) == expected


class TestPreviousDeadline:
    @pytest.mark.parametrize("deadline,rule,done", [
        (datetime(2028, 5, 25, 0, 0), "FREQ=YEARLY", date(2027, 5, 20)),
        (datetime(2029, 5, 25, 0, 0), "FREQ=YEARLY;INTERVAL=2", date(2027, 5, 20)),
        (datetime(2027, 8, 4, 9, 0), "FREQ=MONTHLY;INTERVAL=4", date(2027, 3, 28)),
        (datetime(2026, 11, 8, 3, 0), "FREQ=MONTHLY", date(2026, 10, 5)),
        (datetime(2026, 11, 15, 9, 0), "FREQ=MONTHLY;INTERVAL=3", date(2026, 8, 15)),
        (datetime(2026, 10, 21, 9, 0), "FREQ=DAILY", date(2026, 10, 20)),
        (datetime(2026, 10, 26, 9, 0), "FREQ=WEEKLY", date(2026, 10, 21)),
        (datetime(2026, 10, 30, 9, 0), "FREQ=WEEKLY;BYDAY=FR", date(2026, 10, 23)),
        (datetime(2026, 10, 22, 9, 0), "FREQ=WEEKLY;BYDAY=MO,TH", date(2026, 10, 19)),
    ])
    def test_inverts_next_deadline(self, deadline, rule, done):
        previous = previous_deadline(deadline, rule, done)

        assert previous is not None
        assert previous < deadline
        assert next_deadline(previous, rule, done) == deadline

    def test_deadline_that_was_never_advanced_has_no_previous(self):
        assert previous_deadline(datetime(2026, 10, 23, 9, 0), "FREQ=WEEKLY;BYDAY=FR", date(2026, 10, 23)) is None

    def test_deadline_edited_by_hand_has_no_previous(self):
        assert previous_deadline(datetime(2027, 3, 1, 9, 0), "FREQ=MONTHLY", date(2026, 10, 5)) is None


class TestDeleteCompletion:
    def _completion(self, id=7, occ=date(2026, 10, 5)):
        return MagicMock(id=id, task_id=1, occurrence_date=occ)

    async def test_not_found_returns_false(self, service):
        service._repo.get_task_completion.return_value = None

        assert await service.delete_completion(1, 99) is False
        service._repo.delete_completion.assert_not_called()

    async def test_latest_completion_restores_the_deadline(self, service, mock_provider):
        completion = self._completion()
        service._repo.get_task_completion.return_value = completion
        service._repo.get_task_completions.return_value = [completion]
        service._repo.get_task.return_value = _make_task_orm(
            recurrence_rule="FREQ=MONTHLY", deadline=datetime(2026, 11, 8, 3, 0)
        )
        service._repo.update_task.return_value = _make_task_orm()

        assert await service.delete_completion(1, 7) is True

        service._repo.delete_completion.assert_awaited_once_with(completion)
        service._repo.update_task.assert_called_once_with(1, TaskUpdate(deadline=datetime(2026, 10, 8, 3, 0)))

    async def test_latest_yearly_completion_restores_available_from_too(self, service):
        completion = self._completion(occ=date(2027, 4, 20))
        service._repo.get_task_completion.return_value = completion
        service._repo.get_task_completions.return_value = [completion]
        service._repo.get_task.return_value = _make_task_orm(
            recurrence_rule="FREQ=YEARLY;INTERVAL=2",
            deadline=datetime(2029, 5, 10),
            available_from=datetime(2029, 3, 25),
        )
        service._repo.update_task.return_value = _make_task_orm()

        assert await service.delete_completion(1, 7) is True

        service._repo.update_task.assert_called_once_with(
            1, TaskUpdate(deadline=datetime(2027, 5, 10), available_from=datetime(2027, 3, 25))
        )

    async def test_older_completion_leaves_the_deadline_alone(self, service):
        newer = self._completion(id=8, occ=date(2026, 10, 12))
        older = self._completion(id=7, occ=date(2026, 10, 5))
        service._repo.get_task_completion.return_value = older
        service._repo.get_task_completions.return_value = [newer, older]
        service._repo.get_task.return_value = _make_task_orm(
            recurrence_rule="FREQ=WEEKLY", deadline=datetime(2026, 10, 19, 9, 0)
        )

        assert await service.delete_completion(1, 7) is True

        service._repo.delete_completion.assert_awaited_once_with(older)
        service._repo.update_task.assert_not_called()

    async def test_task_without_deadline_is_left_alone(self, service):
        completion = self._completion()
        service._repo.get_task_completion.return_value = completion
        service._repo.get_task_completions.return_value = [completion]
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule="FREQ=DAILY", deadline=None)

        assert await service.delete_completion(1, 7) is True

        service._repo.update_task.assert_not_called()


class TestCancelTask:
    async def test_cancels_recurring_task(self, service):
        task_orm = _make_task_orm(status="TODO", recurrence_rule="FREQ=DAILY")
        service._repo.get_task.return_value = task_orm
        service._repo.update_task.return_value = _make_task_orm(status="CANCELLED", recurrence_rule="FREQ=DAILY")

        result = await service.cancel_task(1)

        service._repo.update_task.assert_called_once_with(1, TaskUpdate(status="CANCELLED"))
        assert isinstance(result, TaskRead)

    async def test_rejects_non_recurring(self, service):
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule=None)

        with pytest.raises(ValueError, match="not recurring"):
            await service.cancel_task(1)

    async def test_rejects_already_terminal(self, service):
        service._repo.get_task.return_value = _make_task_orm(status="DONE", recurrence_rule="FREQ=DAILY")

        with pytest.raises(ValueError, match="terminal"):
            await service.cancel_task(1)

    async def test_returns_none_when_not_found(self, service):
        service._repo.get_task.return_value = None
        result = await service.cancel_task(999)
        assert result is None


class TestComputeStreak:
    def test_empty_dates_returns_zero(self):
        assert compute_streak([], "FREQ=DAILY", date.today()) == 0

    # --- DAILY ---

    def test_daily_single_today(self):
        today = date(2025, 6, 10)
        assert compute_streak([today], "FREQ=DAILY", today) == 1

    def test_daily_consecutive_days(self):
        today = date(2025, 6, 10)
        dates = [today - timedelta(days=i) for i in range(5)]
        assert compute_streak(dates, "FREQ=DAILY", today) == 5

    def test_daily_streak_counts_if_not_yet_done_today(self):
        today = date(2025, 6, 10)
        yesterday = today - timedelta(days=1)
        dates = [yesterday - timedelta(days=i) for i in range(3)]
        assert compute_streak(dates, "FREQ=DAILY", today) == 3

    def test_daily_streak_broken_if_gap(self):
        today = date(2025, 6, 10)
        dates = [today, today - timedelta(days=2)]  # missed yesterday
        assert compute_streak(dates, "FREQ=DAILY", today) == 1

    def test_daily_streak_zero_if_last_completion_too_old(self):
        today = date(2025, 6, 10)
        assert compute_streak([today - timedelta(days=2)], "FREQ=DAILY", today) == 0

    def test_daily_deduplicates_same_date(self):
        today = date(2025, 6, 10)
        dates = [today, today, today - timedelta(days=1)]
        assert compute_streak(dates, "FREQ=DAILY", today) == 2

    # --- WEEKLY ---

    def test_weekly_single_this_week(self):
        today = date(2025, 6, 10)  # Tuesday
        assert compute_streak([today], "FREQ=WEEKLY", today) == 1

    def test_weekly_consecutive_weeks(self):
        today = date(2025, 6, 10)
        dates = [today - timedelta(weeks=i) for i in range(4)]
        assert compute_streak(dates, "FREQ=WEEKLY", today) == 4

    def test_weekly_streak_zero_if_skipped_week(self):
        today = date(2025, 6, 10)
        dates = [today, today - timedelta(weeks=2)]  # skipped a week
        assert compute_streak(dates, "FREQ=WEEKLY", today) == 1

    def test_weekly_streak_zero_if_too_old(self):
        today = date(2025, 6, 10)
        assert compute_streak([today - timedelta(weeks=2)], "FREQ=WEEKLY", today) == 0

    # --- MONTHLY ---

    def test_monthly_single_this_month(self):
        today = date(2025, 6, 10)
        assert compute_streak([today], "FREQ=MONTHLY", today) == 1

    def test_monthly_consecutive_months(self):
        today = date(2025, 6, 10)
        dates = [date(2025, 6, 5), date(2025, 5, 3), date(2025, 4, 20), date(2025, 3, 1)]
        assert compute_streak(dates, "FREQ=MONTHLY", today) == 4

    def test_monthly_streak_zero_if_skipped_month(self):
        today = date(2025, 6, 10)
        dates = [date(2025, 6, 5), date(2025, 4, 3)]  # skipped May
        assert compute_streak(dates, "FREQ=MONTHLY", today) == 1

    def test_monthly_streak_zero_if_too_old(self):
        today = date(2025, 6, 10)
        assert compute_streak([date(2025, 4, 1)], "FREQ=MONTHLY", today) == 0

    # --- YEARLY / fallback ---

    def test_yearly_returns_total_count(self):
        today = date(2025, 6, 10)
        dates = [date(2025, 1, 1), date(2024, 1, 1), date(2023, 1, 1)]
        assert compute_streak(dates, "FREQ=YEARLY", today) == 3

    def test_unknown_rule_returns_total_count(self):
        today = date(2025, 6, 10)
        dates = [date(2025, 1, 1), date(2024, 6, 15)]
        assert compute_streak(dates, "FREQ=UNKNOWN", today) == 2


class TestParseByday:
    def test_single_day(self):
        assert _parse_byday("FREQ=WEEKLY;BYDAY=MO") == [0]

    def test_multiple_days(self):
        assert _parse_byday("FREQ=WEEKLY;BYDAY=MO,WE,FR") == [0, 2, 4]

    def test_no_byday_returns_none(self):
        assert _parse_byday("FREQ=WEEKLY") is None

    def test_daily_no_byday_returns_none(self):
        assert _parse_byday("FREQ=DAILY") is None

    def test_case_insensitive(self):
        assert _parse_byday("FREQ=WEEKLY;BYDAY=mo,WE") == [0, 2]


class TestIsDueToday:
    def test_daily_always_due(self):
        assert is_due_today("FREQ=DAILY", date(2026, 6, 22)) is True

    def test_weekly_byday_due_on_matching_day(self):
        # 2026-06-21 is a Sunday.
        assert is_due_today("FREQ=WEEKLY;BYDAY=SU", date(2026, 6, 21)) is True

    def test_weekly_byday_not_due_on_other_day(self):
        # 2026-06-22 is a Monday.
        assert is_due_today("FREQ=WEEKLY;BYDAY=SU", date(2026, 6, 22)) is False

    def test_weekly_no_byday_always_due(self):
        assert is_due_today("FREQ=WEEKLY", date(2026, 6, 22)) is True

    def test_monthly_always_due(self):
        assert is_due_today("FREQ=MONTHLY", date(2026, 6, 22)) is True


class TestIsDueTodayLongCycle:
    """Yearly and every-N-months rules are due only from their window before the deadline."""

    def test_yearly_not_due_before_the_default_window(self):
        assert is_due_today("FREQ=YEARLY", date(2027, 5, 10), deadline=datetime(2027, 5, 25)) is False

    def test_yearly_due_inside_the_default_window(self):
        assert is_due_today("FREQ=YEARLY", date(2027, 5, 11), deadline=datetime(2027, 5, 25)) is True

    def test_yearly_stays_due_once_overdue(self):
        assert is_due_today("FREQ=YEARLY", date(2027, 6, 30), deadline=datetime(2027, 5, 25)) is True

    def test_available_from_opens_the_window(self):
        kwargs = dict(deadline=datetime(2027, 5, 10), available_from=datetime(2027, 3, 25))
        assert is_due_today("FREQ=YEARLY;INTERVAL=2", date(2027, 3, 24), **kwargs) is False
        assert is_due_today("FREQ=YEARLY;INTERVAL=2", date(2027, 3, 25), **kwargs) is True

    def test_every_n_months_uses_the_window(self):
        assert is_due_today("FREQ=MONTHLY;INTERVAL=4", date(2027, 3, 1), deadline=datetime(2027, 4, 4)) is False
        assert is_due_today("FREQ=MONTHLY;INTERVAL=4", date(2027, 3, 21), deadline=datetime(2027, 4, 4)) is True

    def test_aware_deadline_is_read_as_a_local_date(self):
        from datetime import timezone
        # 23:30 UTC on 24 May is already 25 May in the configured zone, so the window opens on 11 May.
        deadline = datetime(2027, 5, 24, 23, 30, tzinfo=timezone.utc)
        assert is_due_today("FREQ=YEARLY", date(2027, 5, 10), deadline=deadline) is False
        assert is_due_today("FREQ=YEARLY", date(2027, 5, 11), deadline=deadline) is True

    def test_without_deadline_it_is_always_due(self):
        assert is_due_today("FREQ=YEARLY", date(2027, 1, 1)) is True


class TestIsDoneInCycle:
    def test_empty_dates_returns_false(self):
        assert is_done_in_cycle("FREQ=DAILY", [], date(2026, 7, 20)) is False

    def test_daily_done_only_if_completed_today(self):
        today = date(2026, 7, 20)
        assert is_done_in_cycle("FREQ=DAILY", [today], today) is True
        assert is_done_in_cycle("FREQ=DAILY", [today - timedelta(days=1)], today) is False

    def test_weekly_byday_stays_done_through_rest_of_cycle(self):
        # Completed Sunday (its scheduled day); still "done" checking on Monday, since
        # the next occurrence isn't due until the following Sunday.
        sunday = date(2026, 7, 19)
        monday = date(2026, 7, 20)
        assert is_done_in_cycle("FREQ=WEEKLY;BYDAY=SU", [sunday], monday) is True

    def test_weekly_byday_not_done_if_last_completion_previous_cycle(self):
        last_sunday = date(2026, 7, 12)
        monday = date(2026, 7, 20)
        assert is_done_in_cycle("FREQ=WEEKLY;BYDAY=SU", [last_sunday], monday) is False

    def test_weekly_no_byday_done_if_completed_earlier_same_iso_week(self):
        monday = date(2026, 7, 20)
        wednesday = date(2026, 7, 22)
        assert is_done_in_cycle("FREQ=WEEKLY", [monday], wednesday) is True

    def test_weekly_no_byday_not_done_if_completed_previous_iso_week(self):
        previous_week = date(2026, 7, 13)
        wednesday = date(2026, 7, 22)
        assert is_done_in_cycle("FREQ=WEEKLY", [previous_week], wednesday) is False

    def test_monthly_done_if_completed_earlier_same_month(self):
        today = date(2026, 7, 20)
        assert is_done_in_cycle("FREQ=MONTHLY", [date(2026, 7, 3)], today) is True

    def test_monthly_not_done_if_completed_previous_month(self):
        today = date(2026, 7, 20)
        assert is_done_in_cycle("FREQ=MONTHLY", [date(2026, 6, 30)], today) is False

    def test_unknown_rule_falls_back_to_exact_day(self):
        today = date(2026, 7, 20)
        assert is_done_in_cycle("FREQ=HOURLY", [today], today) is True
        assert is_done_in_cycle("FREQ=HOURLY", [today - timedelta(days=1)], today) is False


class TestIsDoneInCycleLongCycle:
    # Completing on 2027-05-20 moved the deadline from 2027-05-25 to 2028-05-25.
    DONE = [date(2027, 5, 20)]
    ADVANCED = datetime(2028, 5, 25)

    def test_done_the_day_after_completion(self):
        assert is_done_in_cycle("FREQ=YEARLY", self.DONE, date(2027, 5, 21), deadline=self.ADVANCED) is True

    def test_still_done_months_later(self):
        assert is_done_in_cycle("FREQ=YEARLY", self.DONE, date(2028, 1, 10), deadline=self.ADVANCED) is True

    def test_not_done_once_the_next_window_opens(self):
        assert is_done_in_cycle("FREQ=YEARLY", self.DONE, date(2028, 5, 15), deadline=self.ADVANCED) is False

    def test_never_completed_is_not_done(self):
        assert is_done_in_cycle("FREQ=YEARLY", [], date(2027, 5, 15), deadline=datetime(2027, 5, 25)) is False

    def test_two_year_cycle(self):
        done = [date(2027, 4, 20)]
        kwargs = dict(deadline=datetime(2029, 5, 10), available_from=datetime(2029, 3, 25))
        assert is_done_in_cycle("FREQ=YEARLY;INTERVAL=2", done, date(2028, 6, 1), **kwargs) is True
        assert is_done_in_cycle("FREQ=YEARLY;INTERVAL=2", done, date(2029, 3, 26), **kwargs) is False

    def test_without_deadline_done_within_the_last_period(self):
        assert is_done_in_cycle("FREQ=YEARLY", [date(2026, 8, 1)], date(2027, 7, 31)) is True
        assert is_done_in_cycle("FREQ=YEARLY", [date(2026, 8, 1)], date(2027, 8, 1)) is False

    def test_yearly_task_outside_its_window_is_not_pending(self):
        assert is_pending_today(
            "FREQ=YEARLY", False, date(2027, 1, 10), deadline=datetime(2027, 5, 25)
        ) is False


class TestMissedCount:
    # today = Friday 2025-06-06 (weekday 4)
    # week_start = Monday 2025-06-02
    _FRI = date(2025, 6, 6)   # Friday
    _MON = date(2025, 6, 2)
    _TUE = date(2025, 6, 3)
    _WED = date(2025, 6, 4)
    _THU = date(2025, 6, 5)

    # --- WEEKLY with BYDAY ---

    def test_weekly_byday_all_missed(self):
        # MO, WE scheduled; today=Fri; neither done → 2 missed
        assert missed_count("FREQ=WEEKLY;BYDAY=MO,WE", [], self._FRI) == 2

    def test_weekly_byday_one_done(self):
        # MO done, WE missed → 1 missed
        assert missed_count("FREQ=WEEKLY;BYDAY=MO,WE", [self._MON], self._FRI) == 1

    def test_weekly_byday_all_done(self):
        assert missed_count("FREQ=WEEKLY;BYDAY=MO,WE", [self._MON, self._WED], self._FRI) == 0

    def test_weekly_byday_today_scheduled_not_counted(self):
        # FRI is in BYDAY but today hasn't ended → not counted as missed
        assert missed_count("FREQ=WEEKLY;BYDAY=MO,FR", [self._MON], self._FRI) == 0

    def test_weekly_byday_future_day_not_counted(self):
        # Today is Tuesday; WE/FR are future → only MO matters
        tue = date(2025, 6, 3)
        assert missed_count("FREQ=WEEKLY;BYDAY=MO,WE,FR", [], tue) == 1

    def test_weekly_byday_today_is_monday_nothing_missed_yet(self):
        assert missed_count("FREQ=WEEKLY;BYDAY=MO,WE,FR", [], self._MON) == 0

    # --- WEEKLY without BYDAY ---

    def test_weekly_no_byday_friday_not_done(self):
        assert missed_count("FREQ=WEEKLY", [], self._FRI) == 1

    def test_weekly_no_byday_friday_done_earlier(self):
        assert missed_count("FREQ=WEEKLY", [self._MON], self._FRI) == 0

    def test_weekly_no_byday_thursday_not_done(self):
        # Thursday (weekday 3) is below the threshold of 4 → not yet late
        assert missed_count("FREQ=WEEKLY", [], self._THU) == 0

    def test_weekly_no_byday_early_week_not_late(self):
        assert missed_count("FREQ=WEEKLY", [], self._WED) == 0

    # --- MONTHLY ---

    def test_monthly_late_in_month_not_done(self):
        late = date(2025, 6, 25)
        assert missed_count("FREQ=MONTHLY", [], late) == 1

    def test_monthly_late_in_month_done(self):
        late = date(2025, 6, 25)
        assert missed_count("FREQ=MONTHLY", [date(2025, 6, 10)], late) == 0

    def test_monthly_early_in_month_not_late(self):
        early = date(2025, 6, 10)
        assert missed_count("FREQ=MONTHLY", [], early) == 0

    # --- DAILY ---

    def test_daily_always_zero(self):
        assert missed_count("FREQ=DAILY", [], self._FRI) == 0

    # --- Unknown ---

    def test_unknown_rule_returns_zero(self):
        assert missed_count("FREQ=UNKNOWN", [], self._FRI) == 0


class TestGetDistinctTags:
    async def test_delegates_to_repository(self, service):
        service._repo.get_distinct_tags = AsyncMock(return_value=["work", "personal"])

        result = await service.get_distinct_tags()

        assert result == ["work", "personal"]
        service._repo.get_distinct_tags.assert_awaited_once()


class TestUpdateCompletion:
    def _completion(self, occ=date(2026, 9, 1)):
        return MagicMock(id=7, task_id=1, occurrence_date=occ, completed_at=datetime.now(), status="DONE")

    async def test_updates_both_dates(self, service):
        from app.features.organizer.tasks.schemas import TaskCompletionUpdate
        existing = self._completion()
        service._repo.get_task_completion.return_value = existing
        service._repo.get_completion.return_value = None
        service._repo.update_completion.return_value = MagicMock(
            id=7, task_id=1, occurrence_date=date(2026, 8, 1), completed_at=datetime.now(), status="DONE"
        )

        result = await service.update_completion(
            1, 7, TaskCompletionUpdate(occurrence_date=date(2026, 8, 1), completed_on=date(2026, 9, 2))
        )

        service._repo.update_completion.assert_called_once_with(existing, date(2026, 8, 1), date(2026, 9, 2), None)
        assert result.occurrence_date == date(2026, 8, 1)

    async def test_not_found_returns_none(self, service):
        from app.features.organizer.tasks.schemas import TaskCompletionUpdate
        service._repo.get_task_completion.return_value = None

        assert await service.update_completion(1, 99, TaskCompletionUpdate(completed_on=date(2026, 9, 1))) is None
        service._repo.update_completion.assert_not_called()

    async def test_future_date_rejected(self, service):
        from app.features.organizer.tasks.schemas import TaskCompletionUpdate
        service._repo.get_task_completion.return_value = self._completion()

        with pytest.raises(ValueError, match="future"):
            await service.update_completion(
                1, 7, TaskCompletionUpdate(completed_on=date.today() + timedelta(days=1))
            )
        service._repo.update_completion.assert_not_called()

    async def test_occurrence_date_taken_by_another_completion_conflicts(self, service):
        from app.features.organizer.tasks.schemas import TaskCompletionUpdate
        from app.features.organizer.tasks.service import CompletionConflictError
        service._repo.get_task_completion.return_value = self._completion()
        service._repo.get_completion.return_value = MagicMock(id=8)

        with pytest.raises(CompletionConflictError):
            await service.update_completion(1, 7, TaskCompletionUpdate(occurrence_date=date(2026, 8, 1)))
        service._repo.update_completion.assert_not_called()

    async def test_unchanged_occurrence_date_skips_conflict_check(self, service):
        from app.features.organizer.tasks.schemas import TaskCompletionUpdate
        service._repo.get_task_completion.return_value = self._completion(date(2026, 9, 1))
        service._repo.update_completion.return_value = MagicMock(
            id=7, task_id=1, occurrence_date=date(2026, 9, 1), completed_at=datetime.now(), status="DONE"
        )

        await service.update_completion(
            1, 7, TaskCompletionUpdate(occurrence_date=date(2026, 9, 1), completed_on=date(2026, 9, 3))
        )

        service._repo.get_completion.assert_not_called()


class TestIsPendingToday:
    def test_one_off_tasks_are_always_pending(self):
        assert is_pending_today(None, False, date(2026, 6, 22)) is True

    def test_recurring_task_due_today_and_not_done_is_pending(self):
        assert is_pending_today("FREQ=WEEKLY;BYDAY=MO", False, date(2026, 6, 22)) is True

    def test_recurring_task_not_scheduled_today_is_not_pending(self):
        assert is_pending_today("FREQ=WEEKLY;BYDAY=SU", False, date(2026, 6, 22)) is False

    def test_recurring_task_done_this_cycle_is_not_pending(self):
        assert is_pending_today("FREQ=DAILY", True, date(2026, 6, 22)) is False


def _completion_orm(**kwargs):
    defaults = dict(id=1, task_id=1, occurrence_date=date.today(), completed_at=datetime.now(), status="DONE")
    return MagicMock(**{**defaults, **kwargs})


class TestSkipTask:
    async def test_recurring_records_a_skip_and_moves_the_deadline(self, service):
        task = _make_task_orm(recurrence_rule="FREQ=DAILY", deadline=datetime.combine(date.today(), datetime.min.time()))
        service._repo.get_task.return_value = task
        service._repo.get_completion.return_value = None
        service._repo.complete_occurrence.return_value = _completion_orm(status="SKIPPED")
        service.update_task = AsyncMock()

        result = await service.skip_task(1)

        service._repo.complete_occurrence.assert_awaited_once_with(1, local_today(), None, "SKIPPED")
        service.update_task.assert_awaited_once()
        assert result.status == "SKIPPED"

    async def test_one_off_is_cancelled(self, service):
        service._repo.get_task.return_value = _make_task_orm()
        service.update_task = AsyncMock()

        await service.skip_task(1)

        service.update_task.assert_awaited_once_with(1, TaskUpdate(status="CANCELLED", urgency="NORMAL"))
        service._repo.complete_occurrence.assert_not_called()

    @pytest.mark.parametrize("status", ["DONE", "CANCELLED"])
    async def test_closed_one_off_is_rejected(self, service, status):
        service._repo.get_task.return_value = _make_task_orm(status=status)

        with pytest.raises(ValueError, match="terminal"):
            await service.skip_task(1)

    async def test_a_done_occurrence_is_not_turned_into_a_skip(self, service):
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule="FREQ=DAILY")
        service._repo.get_completion.return_value = _completion_orm()

        with pytest.raises(ValueError, match="already done"):
            await service.skip_task(1)

    async def test_future_date_is_rejected(self, service):
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule="FREQ=DAILY")

        with pytest.raises(ValueError, match="future"):
            await service.skip_task(1, local_today() + timedelta(days=1))

    async def test_missing_task_is_none(self, service):
        service._repo.get_task.return_value = None

        assert await service.skip_task(9) is None

    async def test_completing_a_skipped_occurrence_replaces_the_skip(self, service):
        service._repo.get_task.return_value = _make_task_orm(recurrence_rule="FREQ=DAILY", deadline=None)
        skip = _completion_orm(status="SKIPPED")
        service._repo.get_completion.return_value = skip
        service._repo.complete_occurrence.return_value = _completion_orm(id=2)

        result = await service.complete_task(1)

        service._repo.delete_completion.assert_awaited_once_with(skip)
        assert (result.id, result.status) == (2, "DONE")


class TestSkipStats:
    async def test_a_skipped_today_closes_the_cycle_without_counting_as_done(self, service):
        today = local_today()
        service._repo.get_task.return_value = TaskRead(
            id=1, title="Water plants", recurrence_rule="FREQ=DAILY", created_at=datetime(2026, 1, 1)
        )
        service._repo.get_completed_task_ids_for_date.return_value = set()
        service._repo.get_completions_by_task.return_value = {1: [today, today - timedelta(days=1)]}
        service._repo.get_skipped_dates.return_value = {1: {today}}

        task = await service.get_task(1)

        assert (task.is_done_in_cycle, task.is_skipped_in_cycle) == (True, True)
        assert (task.total_completions, task.streak) == (1, 1)

    @pytest.mark.parametrize("rule,step", [
        ("FREQ=DAILY", timedelta(days=1)),
        ("FREQ=WEEKLY", timedelta(weeks=1)),
        ("FREQ=MONTHLY", timedelta(days=31)),
    ])
    def test_a_skip_neither_breaks_nor_adds_to_the_streak(self, rule, step):
        today = date(2026, 12, 15)
        dates = [today, today - step, today - 2 * step]

        assert compute_streak(dates, rule, today, {today - step}) == 2
