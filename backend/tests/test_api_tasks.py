import pytest
import pytest
from datetime import date, datetime
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock
from app.features.organizer.tasks.schemas import BoardTaskRead, TaskBoardRead, TaskCompletionRead, TaskRead

AUTH = {"Authorization": "Bearer test-api-token"}


def _task_read(**kwargs):
    defaults = dict(
        id=1, title="Test Task", status="TODO",
        priority="LOW", urgency="NORMAL", tags=[], is_done_today=False,
        created_at=datetime(2024, 6, 1),
    )
    defaults.update(kwargs)
    return TaskRead(**defaults)


@pytest.fixture
def mock_service():
    svc = AsyncMock()
    svc.get_task.return_value = _task_read()
    svc.get_tasks.return_value = [_task_read()]
    svc.create_task.return_value = _task_read(id=2, title="New Task")
    svc.update_task.return_value = _task_read(status="DONE")
    svc.complete_task.return_value = _task_read(status="DONE", is_done_today=True)
    svc.delete_task.return_value = None
    return svc


@pytest.fixture
def mock_working_memory_service():
    svc = AsyncMock()
    svc.list.return_value = []
    return svc


@pytest.fixture
def mock_reminder_settings():
    svc = AsyncMock()
    svc.get.return_value = MagicMock(undated_task_snooze_days=5)
    return svc


@pytest.fixture
def client(mock_service, mock_working_memory_service, mock_reminder_settings):
    from app.main import app
    from app.dependencies import get_reminder_settings_service, get_task_service, get_working_memory_service
    app.dependency_overrides[get_task_service] = lambda: mock_service
    app.dependency_overrides[get_working_memory_service] = lambda: mock_working_memory_service
    app.dependency_overrides[get_reminder_settings_service] = lambda: mock_reminder_settings
    yield TestClient(app)
    app.dependency_overrides.clear()


class TestGetTaskBoard:
    def test_returns_the_groups(self, client, mock_service):
        item = BoardTaskRead(**_task_read().model_dump(), due_on=date(2024, 6, 2), missed=True)
        mock_service.get_board.return_value = TaskBoardRead(today=[item])

        response = client.get("/organizer/tasks/board", headers=AUTH)

        assert response.status_code == 200
        data = response.json()
        assert list(data) == ["today", "this_week", "next_30_days", "later", "no_date", "done"]
        assert data["today"][0]["due_on"] == "2024-06-02"
        assert data["today"][0]["missed"] is True
        assert data["today"][0]["last_done_on"] is None

    def test_requires_auth(self, client):
        assert client.get("/organizer/tasks/board").status_code == 403


class TestGetCompletedTasks:
    def test_passes_the_page_to_the_service(self, client, mock_service):
        mock_service.get_completed_one_offs.return_value = []

        response = client.get("/organizer/tasks/completed?limit=21&offset=40", headers=AUTH)

        assert response.status_code == 200
        assert response.json() == []
        mock_service.get_completed_one_offs.assert_awaited_once_with(21, 40)

    @pytest.mark.parametrize("query", ["limit=0", "offset=-1"])
    def test_rejects_a_bad_page(self, client, mock_service, query):
        assert client.get(f"/organizer/tasks/completed?{query}", headers=AUTH).status_code == 422

    def test_requires_authentication(self, client, mock_service):
        assert client.get("/organizer/tasks/completed").status_code == 403


class TestGetTasks:
    def test_returns_list(self, client):
        response = client.get("/organizer/tasks/", headers=AUTH)
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["title"] == "Test Task"

    def test_requires_auth(self, client):
        response = client.get("/organizer/tasks/")
        assert response.status_code == 403

    def test_wrong_token_rejected(self, client):
        response = client.get("/organizer/tasks/", headers={"Authorization": "Bearer bad-token"})
        assert response.status_code == 401

    def test_status_filter_passed_to_service(self, client, mock_service):
        client.get("/organizer/tasks/?status=TODO", headers=AUTH)
        filters = mock_service.get_tasks.call_args[0][0]
        assert filters.status == "TODO"

    def test_q_filter_passed_to_service(self, client, mock_service):
        client.get("/organizer/tasks/?q=prep", headers=AUTH)
        filters = mock_service.get_tasks.call_args[0][0]
        assert filters.q == "prep"

    def test_priority_filter_passed_to_service(self, client, mock_service):
        client.get("/organizer/tasks/?priority=HIGH", headers=AUTH)
        filters = mock_service.get_tasks.call_args[0][0]
        assert filters.priority == "HIGH"

    def test_tags_filter_passed_to_service(self, client, mock_service):
        client.get("/organizer/tasks/?tags=work&tags=urgent", headers=AUTH)
        filters = mock_service.get_tasks.call_args[0][0]
        assert filters.tags == ["work", "urgent"]

    def test_limit_filter_passed_to_service(self, client, mock_service):
        client.get("/organizer/tasks/?limit=10", headers=AUTH)
        filters = mock_service.get_tasks.call_args[0][0]
        assert filters.limit == 10

    def test_default_filters_when_no_params(self, client, mock_service):
        client.get("/organizer/tasks/", headers=AUTH)
        filters = mock_service.get_tasks.call_args[0][0]
        assert filters.status == "ALL"
        assert filters.priority == "ALL"
        assert filters.tags is None
        assert filters.limit == 100

    def test_invalid_status_returns_422(self, client):
        response = client.get("/organizer/tasks/?status=INVALID", headers=AUTH)
        assert response.status_code == 422


class TestGetTask:
    def test_found_returns_200(self, client):
        response = client.get("/organizer/tasks/1", headers=AUTH)
        assert response.status_code == 200
        assert response.json()["id"] == 1

    def test_not_found_returns_404(self, client, mock_service):
        mock_service.get_task.return_value = None
        response = client.get("/organizer/tasks/999", headers=AUTH)
        assert response.status_code == 404
        assert response.json()["detail"] == "Task not found"

    def test_requires_auth(self, client):
        response = client.get("/organizer/tasks/1")
        assert response.status_code == 403


class TestCreateTask:
    def test_creates_and_returns_201(self, client):
        payload = {
            "title": "New Task",
            "status": "TODO",
            "priority": "LOW",
            "urgency": "NORMAL",
        }
        response = client.post("/organizer/tasks/", json=payload, headers=AUTH)
        assert response.status_code == 201
        assert response.json()["title"] == "New Task"

    def test_requires_auth(self, client):
        response = client.post("/organizer/tasks/", json={"title": "T"})
        assert response.status_code == 403

    def test_validates_status_field(self, client):
        payload = {"title": "Task", "status": "INVALID_STATUS"}
        response = client.post("/organizer/tasks/", json=payload, headers=AUTH)
        assert response.status_code == 422


class TestUpdateTask:
    def test_updates_and_returns_200(self, client):
        payload = {"status": "DONE"}
        response = client.patch("/organizer/tasks/1", json=payload, headers=AUTH)
        assert response.status_code == 200
        assert response.json()["status"] == "DONE"

    def test_requires_auth(self, client):
        response = client.patch("/organizer/tasks/1", json={"status": "DONE"})
        assert response.status_code == 403

    def test_invalid_task_id_type(self, client):
        response = client.patch("/organizer/tasks/not-an-int", json={"status": "DONE"}, headers=AUTH)
        assert response.status_code == 422


class TestDeleteTask:
    def test_deletes_returns_204(self, client):
        response = client.delete("/organizer/tasks/1", headers=AUTH)
        assert response.status_code == 204

    def test_requires_auth(self, client):
        response = client.delete("/organizer/tasks/1")
        assert response.status_code == 403

    def test_service_called_with_correct_id(self, client, mock_service):
        client.delete("/organizer/tasks/42", headers=AUTH)
        mock_service.delete_task.assert_called_once_with(42)


class TestCompleteTask:
    def test_non_recurring_returns_task_read(self, client, mock_service):
        mock_service.complete_task.return_value = _task_read(status="DONE", is_done_today=True)
        response = client.post("/organizer/tasks/1/complete", headers=AUTH)
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "DONE"
        assert data["is_done_today"] is True

    def test_recurring_returns_task_read_with_is_done_today(self, client, mock_service):
        from datetime import date, datetime, timezone
        completion = TaskCompletionRead(
            id=1, task_id=1,
            occurrence_date=date.today(),
            completed_at=datetime.now(timezone.utc),
        )
        mock_service.complete_task.return_value = completion
        mock_service.get_task.return_value = _task_read(recurrence_rule="FREQ=DAILY")
        response = client.post("/organizer/tasks/1/complete", headers=AUTH)
        assert response.status_code == 200
        assert response.json()["is_done_today"] is True

    def test_past_occurrence_date_does_not_mark_done_today(self, client, mock_service):
        from datetime import date, timedelta, datetime, timezone
        yesterday = date.today() - timedelta(days=1)
        mock_service.complete_task.return_value = TaskCompletionRead(
            id=1, task_id=1, occurrence_date=yesterday, completed_at=datetime.now(timezone.utc)
        )
        mock_service.get_task.return_value = _task_read(recurrence_rule="FREQ=DAILY")
        response = client.post(
            f"/organizer/tasks/1/complete?occurrence_date={yesterday.isoformat()}", headers=AUTH
        )
        assert response.status_code == 200
        assert response.json()["is_done_today"] is False
        mock_service.complete_task.assert_called_once_with(1, yesterday, False)

    def test_backdate_flag_is_forwarded(self, client, mock_service):
        from datetime import date, datetime, timezone
        mock_service.complete_task.return_value = TaskCompletionRead(
            id=1, task_id=1, occurrence_date=date(2026, 9, 10), completed_at=datetime.now(timezone.utc)
        )
        mock_service.get_task.return_value = _task_read(recurrence_rule="FREQ=MONTHLY")
        client.post("/organizer/tasks/1/complete?occurrence_date=2026-09-10&backdate=true", headers=AUTH)
        mock_service.complete_task.assert_called_once_with(1, date(2026, 9, 10), True)

    def test_future_date_returns_400(self, client, mock_service):
        mock_service.complete_task.side_effect = ValueError("Completion date cannot be in the future.")
        response = client.post("/organizer/tasks/1/complete?occurrence_date=2999-01-01", headers=AUTH)
        assert response.status_code == 400

    def test_not_found_returns_404(self, client, mock_service):
        mock_service.complete_task.return_value = None
        response = client.post("/organizer/tasks/999/complete", headers=AUTH)
        assert response.status_code == 404

    def test_requires_auth(self, client):
        response = client.post("/organizer/tasks/1/complete")
        assert response.status_code == 403


class TestSnoozeTask:
    def test_snoozes_and_returns_200(self, client, mock_working_memory_service):
        response = client.post("/organizer/tasks/1/snooze", headers=AUTH)
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == 1
        assert "snoozed_until" in data
        mock_working_memory_service.upsert.assert_awaited_once()

    def test_without_days_uses_the_snooze_setting(self, client, mock_working_memory_service):
        from datetime import datetime, timezone

        before = datetime.now(timezone.utc)
        client.post("/organizer/tasks/1/snooze", headers=AUTH)
        created = mock_working_memory_service.upsert.call_args.args[0]
        assert 4 <= (created.expires_at - before).days <= 5

    def test_respects_explicit_days(self, client, mock_working_memory_service, mock_reminder_settings):
        from datetime import datetime, timezone

        before = datetime.now(timezone.utc)
        client.post("/organizer/tasks/1/snooze?days=3", headers=AUTH)
        mock_reminder_settings.get.assert_not_awaited()
        created = mock_working_memory_service.upsert.call_args.args[0]
        assert 2 <= (created.expires_at - before).days <= 3

    def test_not_found_returns_404(self, client, mock_service):
        mock_service.get_task.return_value = None
        response = client.post("/organizer/tasks/999/snooze", headers=AUTH)
        assert response.status_code == 404

    def test_requires_auth(self, client):
        response = client.post("/organizer/tasks/1/snooze")
        assert response.status_code == 403


class TestGetTaskTags:
    def test_returns_distinct_tags(self, client, mock_service):
        mock_service.get_distinct_tags.return_value = ["personal", "work"]
        response = client.get("/organizer/tasks/tags", headers=AUTH)
        assert response.status_code == 200
        assert response.json() == ["personal", "work"]

    def test_requires_auth(self, client):
        response = client.get("/organizer/tasks/tags")
        assert response.status_code == 403


class TestCancelTask:
    def test_returns_cancelled_task(self, client, mock_service):
        mock_service.cancel_task.return_value = _task_read(status="CANCELLED", recurrence_rule="FREQ=DAILY")
        response = client.post("/organizer/tasks/1/cancel", headers=AUTH)
        assert response.status_code == 200
        assert response.json()["status"] == "CANCELLED"

    def test_non_recurring_returns_400(self, client, mock_service):
        mock_service.cancel_task.side_effect = ValueError("Task is not recurring. Use /done instead.")
        response = client.post("/organizer/tasks/1/cancel", headers=AUTH)
        assert response.status_code == 400

    def test_not_found_returns_404(self, client, mock_service):
        mock_service.cancel_task.return_value = None
        response = client.post("/organizer/tasks/999/cancel", headers=AUTH)
        assert response.status_code == 404

    def test_requires_auth(self, client):
        response = client.post("/organizer/tasks/1/cancel")
        assert response.status_code == 403


class TestDeleteTaskCompletion:
    def test_deletes_completion(self, client, mock_service):
        mock_service.delete_completion.return_value = True

        response = client.delete("/organizer/tasks/1/completions/7", headers=AUTH)

        assert response.status_code == 204
        mock_service.delete_completion.assert_awaited_once_with(1, 7)

    def test_not_found_is_404(self, client, mock_service):
        mock_service.delete_completion.return_value = False

        assert client.delete("/organizer/tasks/1/completions/9", headers=AUTH).status_code == 404

    def test_requires_auth(self, client):
        assert client.delete("/organizer/tasks/1/completions/7").status_code == 403


class TestUpdateTaskCompletion:
    def _read(self):
        from datetime import date, datetime, timezone
        return TaskCompletionRead(
            id=7, task_id=1, occurrence_date=date(2026, 9, 1), completed_at=datetime.now(timezone.utc)
        )

    def test_updates_completion(self, client, mock_service):
        mock_service.update_completion.return_value = self._read()
        response = client.patch(
            "/organizer/tasks/1/completions/7",
            json={"occurrence_date": "2026-09-01", "completed_on": "2026-09-02"},
            headers=AUTH,
        )
        assert response.status_code == 200
        assert response.json()["id"] == 7

    def test_empty_body_is_422(self, client, mock_service):
        assert client.patch("/organizer/tasks/1/completions/7", json={}, headers=AUTH).status_code == 422

    def test_not_found_is_404(self, client, mock_service):
        mock_service.update_completion.return_value = None
        response = client.patch("/organizer/tasks/1/completions/9", json={"completed_on": "2026-09-02"}, headers=AUTH)
        assert response.status_code == 404

    def test_future_date_is_400(self, client, mock_service):
        mock_service.update_completion.side_effect = ValueError("Completion dates cannot be in the future.")
        response = client.patch("/organizer/tasks/1/completions/7", json={"completed_on": "2999-01-01"}, headers=AUTH)
        assert response.status_code == 400

    def test_duplicate_day_is_409(self, client, mock_service):
        from app.features.organizer.tasks.service import CompletionConflictError
        mock_service.update_completion.side_effect = CompletionConflictError("exists")
        response = client.patch("/organizer/tasks/1/completions/7", json={"occurrence_date": "2026-08-01"}, headers=AUTH)
        assert response.status_code == 409

    def test_requires_auth(self, client):
        assert client.patch("/organizer/tasks/1/completions/7", json={"completed_on": "2026-09-02"}).status_code == 403


class TestSkipTask:
    def test_one_off_returns_the_cancelled_task(self, client, mock_service):
        mock_service.skip_task.return_value = _task_read(status="CANCELLED")

        response = client.post("/organizer/tasks/1/skip", headers=AUTH)

        assert response.json()["status"] == "CANCELLED"
        mock_service.skip_task.assert_awaited_once_with(1, None)

    def test_recurring_returns_the_task(self, client, mock_service):
        mock_service.skip_task.return_value = TaskCompletionRead(
            id=3, task_id=1, occurrence_date=date(2026, 9, 1), completed_at=datetime(2026, 9, 1), status="SKIPPED"
        )
        mock_service.get_task.return_value = _task_read(recurrence_rule="FREQ=DAILY", is_skipped_in_cycle=True)

        response = client.post("/organizer/tasks/1/skip?occurrence_date=2026-09-01", headers=AUTH)

        assert response.json()["is_skipped_in_cycle"] is True
        mock_service.skip_task.assert_awaited_once_with(1, date(2026, 9, 1))

    def test_not_found_is_404(self, client, mock_service):
        mock_service.skip_task.return_value = None

        assert client.post("/organizer/tasks/9/skip", headers=AUTH).status_code == 404

    def test_rejected_skip_is_400(self, client, mock_service):
        mock_service.skip_task.side_effect = ValueError("already done")

        assert client.post("/organizer/tasks/1/skip", headers=AUTH).status_code == 400

    def test_requires_auth(self, client):
        assert client.post("/organizer/tasks/1/skip").status_code == 403
