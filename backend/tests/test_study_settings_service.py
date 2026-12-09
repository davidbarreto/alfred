from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.features.study.settings.schemas import StudySettingsUpdate
from app.features.study.settings.service import StudySettingsService


@pytest.fixture
def service():
    svc = StudySettingsService(session=AsyncMock())
    svc._settings = AsyncMock()
    return svc


def _stored(values: dict):
    async def get_value(key):
        return values.get(key)

    return get_value


class TestGet:
    async def test_defaults_when_unset(self, service):
        service._settings.get_value.side_effect = _stored({})
        settings = await service.get()
        assert (settings.weekly_minutes, settings.daily_max_minutes, settings.busy_day_hours) == (300, 45, 9)
        assert settings.rest_days == []
        assert settings.language_minutes_per_quota_unit == 1.0

    async def test_blank_rows_fall_back_to_defaults(self, service):
        service._settings.get_value.side_effect = _stored({"study.weekly_minutes": "", "study.rest_days": ""})
        settings = await service.get()
        assert settings.weekly_minutes == 300
        assert settings.rest_days == []

    async def test_reads_stored_values(self, service):
        service._settings.get_value.side_effect = _stored({
            "study.weekly_minutes": "420", "study.busy_day_hours": "7.5", "study.rest_days": '["sat", "sun"]',
        })
        settings = await service.get()
        assert settings.weekly_minutes == 420
        assert settings.busy_day_hours == 7.5
        assert settings.rest_days == ["sat", "sun"]


class TestUpdate:
    async def test_stores_only_the_fields_sent(self, service):
        service._settings.get_value.side_effect = _stored({})
        await service.update(StudySettingsUpdate(weekly_minutes=360))
        service._settings.set_value.assert_awaited_once_with("study.weekly_minutes", "360")

    async def test_rest_days_are_stored_as_json_and_cleared_with_an_empty_list(self, service):
        service._settings.get_value.side_effect = _stored({})
        await service.update(StudySettingsUpdate(rest_days=["sun", "sat"]))
        service._settings.set_value.assert_awaited_with("study.rest_days", '["sat", "sun"]')
        await service.update(StudySettingsUpdate(rest_days=[]))
        service._settings.set_value.assert_awaited_with("study.rest_days", "")

    @pytest.mark.parametrize(
        ("field", "value"),
        [("weekly_minutes", 10), ("daily_max_minutes", 1), ("busy_day_hours", 0), ("rest_days", ["funday"])],
    )
    def test_rejects_out_of_range(self, field, value):
        with pytest.raises(ValidationError):
            StudySettingsUpdate(**{field: value})
