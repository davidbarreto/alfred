from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.features.finance.projection.schemas import ProjectionMilestone, ProjectionResponse

AUTH = {"Authorization": "Bearer test-api-token"}


@pytest.fixture
def projection():
    svc = AsyncMock()
    svc.project.return_value = ProjectionResponse(
        as_of=date(2026, 12, 14), horizon_months=120, assumptions={}, notes=[],
        milestones=[ProjectionMilestone(code="buffer_1", label="Emergency fund: 1 month", plan="2027-06", current="2027-03", cautious=None)],
    )
    return svc


@pytest.fixture
def client(projection):
    from app.dependencies import get_projection_service
    from app.main import app
    app.dependency_overrides[get_projection_service] = lambda: projection
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_requires_auth(client):
    assert client.get("/finance/projection").status_code == 403


def test_defaults(client, projection):
    body = client.get("/finance/projection", headers=AUTH).json()
    assert body["milestones"][0]["cautious"] is None and body["milestones"][0]["plan"] == "2027-06"
    projection.project.assert_awaited_once_with(Decimal("0"), Decimal("0"), 1, None, Decimal("0"), 120, False)


def test_what_if_parameters(client, projection):
    client.get("/finance/projection?extra_monthly=-50&one_off_amount=800&one_off_in_months=3&prepay_loan_id=4&prepay_amount=500&months=60&series=true", headers=AUTH)
    projection.project.assert_awaited_once_with(Decimal("-50"), Decimal("800"), 3, 4, Decimal("500"), 60, True)


@pytest.mark.parametrize("query", ["months=6", "months=121", "one_off_amount=-1", "one_off_in_months=0", "prepay_amount=-5"])
def test_rejects_out_of_range(client, query):
    assert client.get(f"/finance/projection?{query}", headers=AUTH).status_code == 422
