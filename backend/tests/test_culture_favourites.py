from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.assistant.commands.handlers.favourite import handle_favourite
from app.assistant.commands.resolver import _resolve_fragment
from app.features.culture.constants import normalize_name
from app.features.culture.favourites.repository import FavouriteRepository
from app.features.culture.favourites.schemas import (
    FavouriteCreate, FavouriteFilters, FavouriteRead, FavouriteUpdate, FavouriteUpsert,
)
from app.features.culture.favourites.service import FavouriteConflictError, FavouriteService

AUTH = {"Authorization": "Bearer test-api-token"}
NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)


def _row(**kw):
    base = dict(
        id=1, kind="artist", name="The Examples", normalized_name="the examples", categories=None, rating="like",
        state="confirmed", family=False, source="manual", external_id=None, score=None, created_at=NOW, updated_at=NOW,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _service(existing=None):
    service = FavouriteService(AsyncMock())
    service._repo = AsyncMock()
    service._repo.get_favourite.return_value = existing
    service._repo.get_favourite_by_name.return_value = existing
    service._repo.create_favourite.side_effect = lambda fields: _row(**fields)

    async def update(favourite, changes):
        return _row(**{**vars(favourite), **changes})

    service._repo.update_favourite.side_effect = update
    return service


class TestNormalizeName:
    def test_ignores_case_accents_and_spacing(self):
        assert normalize_name("  Mísia   do  FADO ") == "misia do fado"


class TestSchemas:
    def test_name_is_trimmed_and_cannot_be_blank(self):
        assert FavouriteCreate(kind="artist", name="  The   Examples ").name == "The Examples"
        with pytest.raises(ValidationError):
            FavouriteCreate(kind="artist", name="   ")

    @pytest.mark.parametrize("extra", [{"rating": "love"}, {"rating": "avoid"}, {"family": True}])
    def test_the_scout_cannot_judge(self, extra):
        with pytest.raises(ValidationError):
            FavouriteCreate(kind="artist", name="X", source="scout", **extra)

    def test_an_empty_category_list_means_any(self):
        assert FavouriteUpdate(categories=[]).categories is None


class TestAdd:
    async def test_the_users_favourite_is_confirmed(self):
        service = _service()
        result = await service.add_favourite(FavouriteCreate(kind="band", name="Mísia", rating="love"))
        fields = service._repo.create_favourite.call_args.args[0]
        assert result.created
        assert (fields["state"], fields["normalized_name"], fields["rating"]) == ("confirmed", "misia", "love")

    async def test_a_scouts_favourite_waits_for_the_user(self):
        service = _service()
        await service.add_favourite(FavouriteCreate(kind="company", name="Example Company", source="scout"))
        assert service._repo.create_favourite.call_args.args[0]["state"] == "suggested"

    async def test_the_scout_never_brings_back_a_removed_one(self):
        service = _service(_row(state="removed"))
        result = await service.add_favourite(FavouriteCreate(kind="artist", name="The Examples", source="scout"))
        assert not result.created and result.favourite.state == "removed"
        service._repo.update_favourite.assert_not_called()

    async def test_the_user_brings_back_a_removed_one_and_keeps_what_was_not_said(self):
        service = _service(_row(state="removed", rating="love", source="spotify"))
        result = await service.add_favourite(FavouriteCreate(kind="artist", name="the examples"))
        assert (result.favourite.state, result.favourite.rating, result.favourite.source) == ("confirmed", "love", "manual")


class TestUpdate:
    async def test_a_judged_import_becomes_the_users(self):
        service = _service(_row(source="spotify", state="suggested"))
        result = await service.update_favourite(1, FavouriteUpdate(rating="love"))
        assert (result.rating, result.source) == ("love", "manual")

    async def test_a_rename_onto_another_is_refused(self):
        service = _service(_row())
        service._repo.get_favourite_by_name.return_value = _row(id=2, name="Other")
        with pytest.raises(FavouriteConflictError):
            await service.update_favourite(1, FavouriteUpdate(name="Other"))

    async def test_required_fields_cannot_be_cleared(self):
        with pytest.raises(ValueError):
            await _service(_row()).update_favourite(1, FavouriteUpdate(rating=None))

    async def test_remove_keeps_the_row(self):
        service = _service(_row())
        assert (await service.remove_favourite(1)).state == "removed"

    async def test_unknown_id(self):
        assert await _service().update_favourite(9, FavouriteUpdate(rating="like")) is None


class TestRepositorySql:
    async def _sql(self, **kw):
        session = AsyncMock()
        session.scalars.return_value = MagicMock()
        await FavouriteRepository(session).get_favourites(FavouriteFilters(**kw))
        statement = session.scalars.call_args.args[0]
        return str(statement.compile(dialect=postgresql.asyncpg.dialect()))

    async def test_the_default_list_hides_removed_ones(self):
        assert "favourites.state != " in await self._sql()

    async def test_category_includes_the_ones_for_any(self):
        sql = await self._sql(category="opera")
        assert "categories IS NULL" in sql and "@>" in sql

    async def test_suggestions_come_best_first(self):
        assert "score DESC NULLS LAST" in await self._sql(state="suggested")


class TestRoutes:
    @pytest.fixture
    def service(self):
        from app.dependencies import get_favourite_service
        from app.main import app

        service = AsyncMock()
        app.dependency_overrides[get_favourite_service] = lambda: service
        yield service
        app.dependency_overrides.clear()

    @pytest.fixture
    def client(self):
        from app.main import app
        return TestClient(app)

    def test_requires_auth(self, client, service):
        assert client.get("/culture/favourites").status_code == 403

    @pytest.mark.parametrize("created,code", [(True, 201), (False, 200)])
    def test_add_says_whether_it_created(self, client, service, created, code):
        service.add_favourite.return_value = FavouriteUpsert(created=created, favourite=FavouriteRead.model_validate(_row()))
        response = client.post("/culture/favourites", json={"kind": "artist", "name": "The Examples"}, headers=AUTH)
        assert response.status_code == code

    def test_unknown_favourite_is_404(self, client, service):
        service.get_favourite.return_value = None
        service.remove_favourite.return_value = None
        assert client.get("/culture/favourites/9", headers=AUTH).status_code == 404
        assert client.delete("/culture/favourites/9", headers=AUTH).status_code == 404

    def test_conflict_is_409(self, client, service):
        service.update_favourite.side_effect = FavouriteConflictError("exists")
        assert client.patch("/culture/favourites/1", json={"name": "x"}, headers=AUTH).status_code == 409


class TestCommand:
    def test_parsing(self):
        add = _resolve_fragment("/favouriteadd", ["The", "Examples", "--kind", "band"])
        assert (add.type, add.command, add.args) == ("favourite", "add", {"name": "The Examples", "kind": "band"})
        rate = _resolve_fragment("/favouriterate", ["4", "love"])
        assert rate.args == {"id": "4", "rating": "love"}

    async def test_add_defaults_to_artist(self):
        service = _service()
        result = await handle_favourite("add", {"name": "The Examples", "category": "Concert"}, service)
        assert result["favourite"]["kind"] == "artist" and result["favourite"]["categories"] == ["concert"]

    async def test_rating_a_suggestion_confirms_it(self):
        service = _service(_row(state="suggested"))
        result = await handle_favourite("rate", {"id": "1", "rating": "Love"}, service)
        assert (result["rating"], result["state"]) == ("love", "confirmed")

    async def test_list_passes_filters(self):
        service = AsyncMock()
        service.get_favourites.return_value = []
        await handle_favourite("list", {"kind": "Band", "family": "yes", "limit": "900"}, service)
        filters = service.get_favourites.call_args.args[0]
        assert (filters.kind, filters.family, filters.state, filters.limit) == ("band", True, "active", 500)

    @pytest.mark.parametrize("command,arguments", [
        ("list", {"kind": "nope"}), ("add", {}), ("rate", {"id": "1"}), ("rate", {"id": "x"}), ("nope", {}),
    ])
    async def test_bad_input_is_400(self, command, arguments):
        with pytest.raises(HTTPException) as error:
            await handle_favourite(command, arguments, _service(_row()))
        assert error.value.status_code == 400

    async def test_unknown_id_is_404(self):
        with pytest.raises(HTTPException) as error:
            await handle_favourite("remove", {"id": "9"}, _service())
        assert error.value.status_code == 404
