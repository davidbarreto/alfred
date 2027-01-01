from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.features.culture.settings.schemas import (
    CultureSettingsRead, CultureSettingsUpdate, parse_category_activities,
)
from app.features.culture.settings.service import CultureSettingsService

AUTH = {"Authorization": "Bearer test-api-token"}


def _service(stored=None):
    service = CultureSettingsService(AsyncMock())
    service._settings = AsyncMock()
    service._settings.list_values.return_value = stored or {}
    return service


class TestSchema:
    def test_lists_are_tidied(self):
        update = CultureSettingsUpdate(usual_countries="pt, es,pt", short_trip_cities=" Paris ,, Rome ", budget_tag=" Events ")
        assert (update.usual_countries, update.short_trip_cities, update.budget_tag) == ("PT, ES", "Paris, Rome", "events")

    def test_countries_must_be_codes(self):
        with pytest.raises(ValidationError):
            CultureSettingsUpdate(usual_countries="Portugal")

    def test_activity_lines(self):
        assert parse_category_activities("Concert: Live music\n\nopera: Opera") == {"concert": "Live music", "opera": "Opera"}
        for bad in ("circus: Circus", "concert", "concert:"):
            with pytest.raises(ValueError):
                parse_category_activities(bad)


class TestService:
    async def test_defaults_without_rows(self):
        assert await _service().get() == CultureSettingsRead()

    async def test_stored_values_win_and_an_empty_text_stays_empty(self):
        settings = await _service({
            "culture.usual_countries": "", "culture.import_enabled": "0", "culture.ticket_price_limit_eur": "60",
        }).get()
        assert (settings.usual_countries, settings.import_enabled, settings.ticket_price_limit_eur) == ("", False, 60)

    async def test_update_writes_only_what_was_sent(self):
        service = _service()
        await service.update(CultureSettingsUpdate(import_enabled=False, companions=""))
        written = {call.args[0]: call.args[1] for call in service._settings.set_value.await_args_list}
        assert written == {"culture.import_enabled": "0", "culture.companions": ""}


class TestRoutes:
    def test_get_and_put(self):
        from app.dependencies import get_culture_settings_service
        from app.main import app

        service = AsyncMock()
        service.get.return_value = CultureSettingsRead()
        service.update.return_value = CultureSettingsRead()
        app.dependency_overrides[get_culture_settings_service] = lambda: service
        try:
            client = TestClient(app)
            assert client.get("/culture/settings", headers=AUTH).status_code == 200
            assert client.put("/culture/settings", json={"import_enabled": False}, headers=AUTH).status_code == 200
            assert client.get("/culture/settings").status_code == 403
        finally:
            app.dependency_overrides.clear()
