from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.features.travel.constants import TRAVELER_NEEDS
from app.features.travel.errors import TravelNotFoundError
from app.features.travel.travelers.schemas import TravelerCreate, TravelerRead, TravelerUpdate, age_on_trip
from app.features.travel.travelers.service import TravelerService
from app.features.travel.travelers.tables import TripTraveler

AUTH = {"Authorization": "Bearer test-api-token"}
NOW = datetime(2026, 11, 1, tzinfo=timezone.utc)
START = date(2026, 12, 17)


def _row(id=1, label="child", age=None, birth_year=None, needs=()):
    return SimpleNamespace(
        id=id, trip_id=1, label=label, age=age, birth_year=birth_year, needs=list(needs), created_at=NOW, updated_at=NOW,
    )


class TestAgeOnTrip:
    def test_a_stated_age_is_used_as_is(self):
        assert age_on_trip(7, None, START) == 7

    def test_a_birth_year_is_worked_out_on_the_start_date(self):
        assert age_on_trip(None, 2020, START) == 6

    def test_unknown_is_none(self):
        assert age_on_trip(None, None, START) is None

    def test_never_negative(self):
        assert age_on_trip(None, 2030, START) == 0


class TestSchemas:
    def test_needs_are_deduplicated_in_the_fixed_order(self):
        data = TravelerCreate(trip_id=1, label="x", needs=["no_stairs", "wheelchair", "no_stairs"])
        assert data.needs == ["wheelchair", "no_stairs"]

    def test_the_needs_set_is_the_fixed_one(self):
        assert TRAVELER_NEEDS == ("wheelchair", "stroller", "limited_walking", "no_stairs", "heat_sensitive", "no_heights")

    def test_an_unknown_need_is_refused(self):
        with pytest.raises(ValidationError):
            TravelerCreate(trip_id=1, label="x", needs=["jetpack"])

    def test_age_and_birth_year_together_are_refused(self):
        with pytest.raises(ValidationError):
            TravelerCreate(trip_id=1, label="x", age=5, birth_year=2020)

    def test_a_blank_label_is_refused_and_the_label_is_trimmed(self):
        with pytest.raises(ValidationError):
            TravelerCreate(trip_id=1, label="   ")
        assert TravelerCreate(trip_id=1, label=" child ").label == "child"

    def test_update_only_carries_what_was_sent(self):
        assert TravelerUpdate(needs=[]).model_dump(exclude_unset=True) == {"needs": []}

    def test_a_birth_year_in_the_future_century_is_refused(self):
        with pytest.raises(ValidationError):
            TravelerCreate(trip_id=1, label="x", birth_year=2200)


class TestTable:
    def test_database_checks_exist(self):
        names = {c.name for c in TripTraveler.__table__.constraints if c.name}
        assert {
            "ck_travel_trip_travelers_age", "ck_travel_trip_travelers_birth_year",
            "ck_travel_trip_travelers_age_or_birth_year", "ck_travel_trip_travelers_needs",
        } <= names


def _service(trip=True):
    service = TravelerService(AsyncMock())
    service._repo = AsyncMock()
    service._trip_repo = AsyncMock()
    service._trip_repo.get_trip.return_value = SimpleNamespace(id=1, start_date=START) if trip else None
    return service


class TestService:
    async def test_list_computes_the_age_on_the_trip(self):
        service = _service()
        service._repo.get_travelers.return_value = [_row(birth_year=2020), _row(id=2, age=70)]
        people = await service.get_travelers(1)
        assert [p.age_on_trip for p in people] == [6, 70]

    async def test_list_of_an_unknown_trip_raises(self):
        with pytest.raises(TravelNotFoundError):
            await _service(trip=False).get_travelers(1)

    async def test_create_checks_the_trip(self):
        service = _service(trip=False)
        with pytest.raises(TravelNotFoundError):
            await service.create_traveler(TravelerCreate(trip_id=1, label="x"))
        service._repo.create_traveler.assert_not_called()

    async def test_create_stores_the_fields(self):
        service = _service()
        service._repo.create_traveler.return_value = _row(age=4, needs=["stroller"])
        read = await service.create_traveler(TravelerCreate(trip_id=1, label="child", age=4, needs=["stroller"]))
        assert service._repo.create_traveler.await_args.args[0] == {
            "trip_id": 1, "label": "child", "age": 4, "birth_year": None, "needs": ["stroller"],
        }
        assert read.age_on_trip == 4

    async def test_setting_a_birth_year_clears_the_age(self):
        service = _service()
        service._repo.get_traveler.return_value = _row(age=5)
        service._repo.update_traveler.return_value = _row(birth_year=2020)
        await service.update_traveler(1, TravelerUpdate(birth_year=2020))
        assert service._repo.update_traveler.await_args.args[1] == {"birth_year": 2020, "age": None}

    async def test_setting_an_age_clears_the_birth_year(self):
        service = _service()
        service._repo.get_traveler.return_value = _row(birth_year=2020)
        service._repo.update_traveler.return_value = _row(age=9)
        await service.update_traveler(1, TravelerUpdate(age=9))
        assert service._repo.update_traveler.await_args.args[1] == {"age": 9, "birth_year": None}

    async def test_clearing_the_age_leaves_the_birth_year(self):
        service = _service()
        service._repo.get_traveler.return_value = _row(age=5)
        service._repo.update_traveler.return_value = _row()
        await service.update_traveler(1, TravelerUpdate(age=None))
        assert service._repo.update_traveler.await_args.args[1] == {"age": None}

    async def test_a_null_label_or_needs_is_refused(self):
        service = _service()
        service._repo.get_traveler.return_value = _row()
        for field in ("label", "needs"):
            with pytest.raises(ValueError):
                await service.update_traveler(1, TravelerUpdate(**{field: None}))

    async def test_update_unknown_is_none_and_delete_unknown_is_false(self):
        service = _service()
        service._repo.get_traveler.return_value = None
        assert await service.update_traveler(9, TravelerUpdate(label="x")) is None
        assert await service.delete_traveler(9) is False

    async def test_delete(self):
        service = _service()
        service._repo.get_traveler.return_value = _row()
        assert await service.delete_traveler(1) is True
        service._repo.delete_traveler.assert_awaited_once()


def _read(id=1, **kw):
    return TravelerRead(
        id=id, trip_id=1, label="child", age=4, birth_year=None, age_on_trip=4, needs=["stroller"],
        created_at=NOW, updated_at=NOW, **kw,
    )


@pytest.fixture
def api():
    from app import dependencies as deps
    from app.main import app

    service = AsyncMock()
    app.dependency_overrides[deps.get_traveler_service] = lambda: service
    yield TestClient(app), service
    app.dependency_overrides.clear()


class TestApi:
    def test_list(self, api):
        client, service = api
        service.get_travelers.return_value = [_read()]
        r = client.get("/travel/trips/1/travelers", headers=AUTH)
        assert r.status_code == 200 and r.json()[0]["age_on_trip"] == 4

    def test_list_unknown_trip_is_404(self, api):
        client, service = api
        service.get_travelers.side_effect = TravelNotFoundError("Trip 9 not found")
        assert client.get("/travel/trips/9/travelers", headers=AUTH).status_code == 404

    def test_create(self, api):
        client, service = api
        service.create_traveler.return_value = _read()
        r = client.post("/travel/travelers", headers=AUTH, json={"trip_id": 1, "label": "child", "age": 4, "needs": ["stroller"]})
        assert r.status_code == 201 and r.json()["needs"] == ["stroller"]

    def test_create_with_both_age_and_birth_year_is_422(self, api):
        client, _ = api
        r = client.post("/travel/travelers", headers=AUTH, json={"trip_id": 1, "label": "x", "age": 4, "birth_year": 2022})
        assert r.status_code == 422

    def test_create_with_an_unknown_need_is_422(self, api):
        client, _ = api
        assert client.post("/travel/travelers", headers=AUTH, json={"trip_id": 1, "label": "x", "needs": ["jetpack"]}).status_code == 422

    def test_create_unknown_trip_is_404(self, api):
        client, service = api
        service.create_traveler.side_effect = TravelNotFoundError("Trip 1 not found")
        assert client.post("/travel/travelers", headers=AUTH, json={"trip_id": 1, "label": "x"}).status_code == 404

    def test_get_update_delete(self, api):
        client, service = api
        service.get_traveler.return_value = _read()
        assert client.get("/travel/travelers/1", headers=AUTH).status_code == 200
        service.update_traveler.return_value = _read()
        assert client.patch("/travel/travelers/1", headers=AUTH, json={"label": "kid"}).status_code == 200
        service.delete_traveler.return_value = True
        assert client.delete("/travel/travelers/1", headers=AUTH).status_code == 204

    def test_missing_is_404(self, api):
        client, service = api
        service.get_traveler.return_value = None
        service.update_traveler.return_value = None
        service.delete_traveler.return_value = False
        assert client.get("/travel/travelers/9", headers=AUTH).status_code == 404
        assert client.patch("/travel/travelers/9", headers=AUTH, json={"label": "x"}).status_code == 404
        assert client.delete("/travel/travelers/9", headers=AUTH).status_code == 404

    def test_update_value_error_is_422(self, api):
        client, service = api
        service.update_traveler.side_effect = ValueError("label cannot be null")
        assert client.patch("/travel/travelers/1", headers=AUTH, json={"label": "x"}).status_code == 422

    def test_requires_auth(self, api):
        client, _ = api
        assert client.get("/travel/trips/1/travelers").status_code in (401, 403)
