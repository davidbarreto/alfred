from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.features.study.plans.schemas import StudyPlanRead, StudyPlanUnitRead
from app.features.study.tracks.schemas import StudyTrackRead
from app.features.study.tracks.service import TrackNameTakenError
from app.features.study.units.schemas import StudyUnitWithItemsRead
from app.features.study.units.service import InvalidUnitActionError

AUTH = {"Authorization": "Bearer test-api-token"}
_NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def _unit(unit_id=7, status="current") -> StudyUnitWithItemsRead:
    return StudyUnitWithItemsRead(
        id=unit_id, plan_id=3, position=0, title="Triads", concept=None, material=None, objective="clean at 100",
        status=status, started_at=_NOW, done_at=None, items=[],
    )


def _plan(units=()) -> StudyPlanRead:
    return StudyPlanRead(
        id=3, track_id=1, title="Arpeggios", goal="Connect arpeggios", priority="medium", status="active",
        activated_at=_NOW, completed_at=None, tags=[], items=[],
        units=[StudyPlanUnitRead(**u.model_dump(exclude={"items"})) for u in units], created_at=_NOW, updated_at=_NOW,
    )


def _track() -> StudyTrackRead:
    return StudyTrackRead(
        id=4, name="Guitar", description=None, is_active=True, weekly_minutes=210, review_every_days=7,
        level_scale="grade", paused_until=None, created_at=_NOW, updated_at=_NOW,
    )


@pytest.fixture
def unit_service():
    svc = AsyncMock()
    svc.get_units.return_value = [_unit()]
    svc.add_unit.return_value = [_unit(), _unit(8, "locked")]
    svc.reorder_units.return_value = [_unit()]
    svc.update_unit.return_value = _unit()
    svc.delete_unit.return_value = True
    svc.reach_unit.return_value = _plan([_unit(7, "done")])
    return svc


@pytest.fixture
def plan_service():
    svc = AsyncMock()
    svc.create_path.return_value = _plan([_unit()])
    return svc


@pytest.fixture
def track_service():
    svc = AsyncMock()
    svc.get_track.return_value = _track()
    svc.create_track.return_value = _track()
    return svc


@pytest.fixture
def client(unit_service, plan_service, track_service):
    from app.dependencies import get_study_plan_service, get_study_track_service, get_study_unit_service
    from app.main import app
    app.dependency_overrides[get_study_unit_service] = lambda: unit_service
    app.dependency_overrides[get_study_plan_service] = lambda: plan_service
    app.dependency_overrides[get_study_track_service] = lambda: track_service
    yield TestClient(app)
    app.dependency_overrides.clear()


_PATH = {
    "track_id": 4, "title": "Arpeggios", "goal": "Connect arpeggios",
    "items": [{"description": "Warm-up", "role": "warmup"}],
    "units": [{"title": "Triads", "objective": "clean at 100", "items": [{"description": "Sweep"}]}],
}


class TestTracks:
    def test_create_track(self, client, track_service):
        response = client.post("/study/tracks", json={"name": "Guitar", "weekly_minutes": 210}, headers=AUTH)
        assert response.status_code == 201 and response.json()["name"] == "Guitar"

    def test_duplicate_track_is_409(self, client, track_service):
        track_service.create_track.side_effect = TrackNameTakenError("Guitar")
        assert client.post("/study/tracks", json={"name": "Guitar"}, headers=AUTH).status_code == 409


class TestPaths:
    def test_create_path(self, client, plan_service):
        response = client.post("/study/paths", json=_PATH, headers=AUTH)
        assert response.status_code == 201
        assert response.json()["units"][0]["status"] == "current"
        data = plan_service.create_path.await_args.args[0]
        assert data.units[0].items[0].description == "Sweep"

    def test_path_needs_a_unit(self, client):
        assert client.post("/study/paths", json=_PATH | {"units": []}, headers=AUTH).status_code == 422

    def test_unknown_track_is_404(self, client, track_service):
        track_service.get_track.return_value = None
        assert client.post("/study/paths", json=_PATH, headers=AUTH).status_code == 404

    def test_requires_auth(self, client):
        assert client.post("/study/paths", json=_PATH).status_code == 403


class TestUnits:
    def test_list(self, client):
        response = client.get("/study/plans/3/units", headers=AUTH)
        assert response.status_code == 200 and response.json()[0]["id"] == 7

    def test_list_missing_plan_is_404(self, client, unit_service):
        unit_service.get_units.return_value = None
        assert client.get("/study/plans/3/units", headers=AUTH).status_code == 404

    def test_add(self, client, unit_service):
        response = client.post("/study/plans/3/units", json={"title": "Sevenths", "objective": "x", "position": 1}, headers=AUTH)
        assert response.status_code == 201 and len(response.json()) == 2

    def test_add_before_current_is_409(self, client, unit_service):
        unit_service.add_unit.side_effect = InvalidUnitActionError("A new unit goes after the current one")
        assert client.post("/study/plans/3/units", json={"title": "x", "objective": "y"}, headers=AUTH).status_code == 409

    def test_reorder(self, client, unit_service):
        assert client.post("/study/plans/3/units/reorder", json={"unit_ids": [9, 8]}, headers=AUTH).status_code == 200
        assert unit_service.reorder_units.await_args.args == (3, [9, 8])

    def test_update(self, client):
        assert client.patch("/study/units/7", json={"objective": "clean at 110"}, headers=AUTH).status_code == 200

    def test_delete(self, client, unit_service):
        assert client.delete("/study/units/8", headers=AUTH).status_code == 204
        unit_service.delete_unit.side_effect = InvalidUnitActionError("Only a locked unit can be deleted")
        assert client.delete("/study/units/7", headers=AUTH).status_code == 409

    def test_reached_returns_the_plan_with_the_completion_suggestion(self, client):
        response = client.post("/study/units/7/reached", headers=AUTH)
        assert response.status_code == 200 and response.json()["completion_suggested"] is True

    def test_reached_missing_unit_is_404(self, client, unit_service):
        unit_service.reach_unit.return_value = None
        assert client.post("/study/units/99/reached", headers=AUTH).status_code == 404
