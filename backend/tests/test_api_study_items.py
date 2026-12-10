from datetime import date, datetime, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.features.study.items.service import InvalidItemActionError
from app.features.study.logs.schemas import StudyLogRead
from app.features.study.plans.schemas import StudyPlanItemRead
from app.features.study.today.schemas import StudyBudgetHistoryRead, StudyBudgetRead, StudyTodayRead

AUTH = {"Authorization": "Bearer test-api-token"}
_NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def _item() -> StudyPlanItemRead:
    return StudyPlanItemRead(
        id=5, plan_id=1, unit_id=None, role=None, kind="drill", description="Spider", url=None, material=None,
        position=0, minutes=15, cadence_rule="FREQ=DAILY", objective=None, target=None, target_unit=None,
        comparator=None, objective_reached_at=None, due_at=None, last_review_at=None, repetitions=0, lapses=0,
        snoozed_until=None, retired_at=None, source_type="manual", source_id=None, reason=None,
    )


def _log() -> StudyLogRead:
    return StudyLogRead(
        id=1, item_id=5, done_at=datetime(2026, 12, 9, 9, 0), minutes=None, value=None, rating=3, source="portal",
        note=None,
    )


@pytest.fixture
def item_service():
    svc = AsyncMock()
    svc.get_item.return_value = _item()
    svc.log_item.return_value = _log()
    for action in ("update_item", "skip_item", "mark_objective_reached", "retire_item"):
        getattr(svc, action).return_value = _item()
    svc.get_logs.return_value = [_log()]
    return svc


@pytest.fixture
def today_service():
    svc = AsyncMock()
    budget = StudyBudgetRead(week_start=_NOW.date(), weekly_minutes=300, logged=0, committed=0, tracks=[])
    svc.get_budget.return_value = budget
    svc.get_today.return_value = StudyTodayRead(
        date=_NOW.date(), mode="normal", reason=None, minutes=0, items=[], budget=budget, review_due=[],
        idle_tracks=[],
    )
    return svc


@pytest.fixture
def plan_service():
    svc = AsyncMock()
    svc.get_plan.return_value = object()
    return svc


@pytest.fixture
def client(item_service, today_service, plan_service):
    from app.dependencies import get_study_item_service, get_study_plan_service, get_study_today_service
    from app.main import app
    app.dependency_overrides[get_study_item_service] = lambda: item_service
    app.dependency_overrides[get_study_today_service] = lambda: today_service
    app.dependency_overrides[get_study_plan_service] = lambda: plan_service
    yield TestClient(app)
    app.dependency_overrides.clear()


class TestLog:
    def test_log_returns_201_and_maps_the_web_client_to_portal(self, client, item_service):
        response = client.post("/study/items/5/log", json={"rating": 3}, headers=AUTH | {"X-Alfred-Client": "web"})
        assert response.status_code == 201
        assert item_service.log_item.call_args.args[2] == "portal"

    def test_the_session_page_says_so_explicitly(self, client, item_service):
        client.post("/study/items/5/log", json={"source": "session", "value": 96}, headers=AUTH | {"X-Alfred-Client": "web"})
        assert item_service.log_item.call_args.args[2] == "session"

    def test_n8n_logs_come_from_telegram(self, client, item_service):
        client.post("/study/items/5/log", json={}, headers=AUTH | {"X-Alfred-Client": "n8n"})
        assert item_service.log_item.call_args.args[2] == "telegram"

    def test_other_clients_count_as_mcp(self, client, item_service):
        client.post("/study/items/5/log", json={}, headers=AUTH | {"X-Alfred-Client": "claude"})
        assert item_service.log_item.call_args.args[2] == "mcp"

    def test_rating_out_of_range_is_422(self, client):
        assert client.post("/study/items/5/log", json={"rating": 5}, headers=AUTH).status_code == 422

    def test_missing_item_is_404(self, client, item_service):
        item_service.log_item.return_value = None
        assert client.post("/study/items/9/log", json={}, headers=AUTH).status_code == 404

    def test_invalid_action_is_409(self, client, item_service):
        item_service.log_item.side_effect = InvalidItemActionError("This item is retired")
        assert client.post("/study/items/5/log", json={}, headers=AUTH).status_code == 409


class TestActions:
    @pytest.mark.parametrize(
        ("path", "method"),
        [("skip", "skip_item"), ("objective-reached", "mark_objective_reached"), ("retire", "retire_item")],
    )
    def test_action_returns_the_item(self, client, item_service, path, method):
        assert client.post(f"/study/items/5/{path}", headers=AUTH).json()["id"] == 5
        getattr(item_service, method).assert_awaited_once_with(5)

    @pytest.mark.parametrize("path, method", [("skip", "skip_item"), ("objective-reached", "mark_objective_reached")])
    def test_action_conflict_and_missing(self, client, item_service, path, method):
        getattr(item_service, method).side_effect = InvalidItemActionError("nope")
        assert client.post(f"/study/items/5/{path}", headers=AUTH).status_code == 409
        getattr(item_service, method).side_effect = None
        getattr(item_service, method).return_value = None
        assert client.post(f"/study/items/5/{path}", headers=AUTH).status_code == 404

    def test_patch_item(self, client, item_service):
        assert client.patch("/study/items/5", json={"minutes": 20}, headers=AUTH).status_code == 200
        assert item_service.update_item.call_args.args[1].minutes == 20

    def test_patch_rejects_a_bad_cadence(self, client):
        assert client.patch("/study/items/5", json={"cadence_rule": "bad"}, headers=AUTH).status_code == 422

    def test_logs_of_missing_item_is_404(self, client, item_service):
        item_service.get_item.return_value = None
        assert client.get("/study/items/9/logs", headers=AUTH).status_code == 404

    def test_list_logs(self, client):
        assert client.get("/study/items/5/logs", headers=AUTH).json()[0]["rating"] == 3


class TestPlanItems:
    def test_add_item_to_a_plan(self, client, item_service):
        item_service.create_item.return_value = _item()
        body = {"description": "Spider", "kind": "drill", "cadence_rule": "FREQ=DAILY", "minutes": 15}
        assert client.post("/study/plans/1/items", json=body, headers=AUTH).status_code == 201

    def test_add_item_to_a_missing_plan_is_404(self, client, plan_service):
        plan_service.get_plan.return_value = None
        assert client.post("/study/plans/9/items", json={"description": "x"}, headers=AUTH).status_code == 404

    def test_a_drill_without_cadence_is_422(self, client):
        assert client.post(
            "/study/plans/1/items", json={"description": "x", "kind": "drill"}, headers=AUTH
        ).status_code == 422


class TestToday:
    def test_track_tab(self, client, today_service):
        assert client.get("/study/today?track_id=2", headers=AUTH).status_code == 200
        assert today_service.get_today.await_args.kwargs == {"track_id": 2}
        today_service.get_today.return_value = None
        assert client.get("/study/today?track_id=9", headers=AUTH).status_code == 404

    def test_today(self, client):
        assert client.get("/study/today", headers=AUTH).json()["mode"] == "normal"

    def test_budget(self, client):
        assert client.get("/study/budget", headers=AUTH).json()["weekly_minutes"] == 300

    def test_budget_history(self, client, today_service):
        today_service.get_budget_history.return_value = StudyBudgetHistoryRead(weeks=[_NOW.date()], tracks=[])
        assert client.get("/study/budget/history?weeks=8", headers=AUTH).status_code == 200
        assert today_service.get_budget_history.await_args.args == (8,)
        assert client.get("/study/budget/history?weeks=60", headers=AUTH).status_code == 422

    def test_requires_auth(self, client):
        assert client.get("/study/today").status_code == 403


class TestRecentLogs:
    def test_recent_logs_are_paginated(self, client, item_service):
        item_service.get_recent_logs.return_value = []
        assert client.get("/study/logs?limit=5&offset=10", headers=AUTH).json() == []
        item_service.get_recent_logs.assert_awaited_once_with(5, 10, None, None)

    def test_filtered_by_track_and_since(self, client, item_service):
        item_service.get_recent_logs.return_value = []
        client.get("/study/logs?track_id=2&since=2026-12-01", headers=AUTH)
        assert item_service.get_recent_logs.await_args.args == (20, 0, 2, date(2026, 12, 1))

    def test_progress_needs_since(self, client, item_service):
        item_service.get_progress.return_value = []
        assert client.get("/study/logs/progress", headers=AUTH).status_code == 422
        assert client.get("/study/logs/progress?since=2026-12-01&track_id=2", headers=AUTH).status_code == 200
        assert item_service.get_progress.await_args.args == (date(2026, 12, 1), 2)

    def test_limit_is_capped(self, client):
        assert client.get("/study/logs?limit=500", headers=AUTH).status_code == 422
