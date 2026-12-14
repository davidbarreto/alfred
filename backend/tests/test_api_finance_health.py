from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.features.finance.health.schemas import HealthMetrics, HealthResponse, HealthSnapshotRead, HealthWarning

AUTH = {"Authorization": "Bearer test-api-token"}
D = Decimal


@pytest.fixture
def health():
    svc = AsyncMock()
    svc.checkup.return_value = HealthResponse(
        period_from=date(2026, 1, 1), period_to=date(2026, 12, 14), score=72, confidence="ok", components=[],
        metrics=HealthMetrics(
            income_monthly=D("2000"), income_source="median", expenses_typical=D("1500"), savings_rate=D("0.15"),
            fixed_costs_monthly=D("600"), debt_payments_monthly=D("200"), fixed_cost_share=D("0.3"), debt_share=D("0.1"),
            emergency_fund_months=D("6"), emergency_fund_balance=D("9000"), emergency_fund_target=D("9000"), net_worth=D("20000"),
            net_worth_change_6m=D("1000"), net_worth_change_12m=D("2000"), months_with_data=12, missing_months=0,
        ),
        warnings=[HealthWarning(code="low_confidence", severity="info", title="t", evidence="e", suggestion="s")], tips=[], notes=[],
    )
    snapshot = HealthSnapshotRead(
        id=1, taken_at=datetime(2026, 12, 14), period_from=date(2026, 1, 1), period_to=date(2026, 12, 14), score=72,
        confidence="ok", components=[], metrics={}, warnings=[], tips=[], notes="n",
    )
    svc.snapshot.return_value = snapshot
    svc.history.return_value = [snapshot]
    return svc


@pytest.fixture
def client(health):
    from app.dependencies import get_health_service
    from app.main import app
    app.dependency_overrides[get_health_service] = lambda: health
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_requires_auth(client):
    assert client.get("/finance/health").status_code == 403


def test_checkup(client):
    body = client.get("/finance/health", headers=AUTH).json()
    assert body["score"] == 72 and body["warnings"][0]["code"] == "low_confidence"


def test_store_snapshot_passes_notes(client, health):
    response = client.post("/finance/health/snapshots", json={"notes": "n"}, headers=AUTH)
    assert response.status_code == 201 and response.json()["id"] == 1
    assert health.snapshot.await_args.args[0].notes == "n"


def test_snapshot_notes_are_length_limited(client):
    assert client.post("/finance/health/snapshots", json={"notes": "x" * 2001}, headers=AUTH).status_code == 422


def test_list_snapshots(client, health):
    assert client.get("/finance/health/snapshots?limit=3", headers=AUTH).json()[0]["id"] == 1
    health.history.assert_awaited_once_with(3)
    assert client.get("/finance/health/snapshots?limit=0", headers=AUTH).status_code == 422
