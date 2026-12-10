from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.features.study.budget.service import StudyBudgetService
from app.features.study.settings.schemas import StudySettingsRead


@pytest.fixture
def service():
    svc = StudyBudgetService(AsyncMock())
    svc._tracks = AsyncMock()
    svc._logs = AsyncMock()
    svc._settings = AsyncMock()
    svc._settings.get.return_value = StudySettingsRead(weekly_minutes=300)
    svc._tracks.get_tracks.return_value = [
        SimpleNamespace(id=1, name="Software Engineering", is_active=True, weekly_minutes=None),
        SimpleNamespace(id=2, name="Guitar", is_active=True, weekly_minutes=150),
        SimpleNamespace(id=3, name="Old", is_active=False, weekly_minutes=None),
    ]
    return svc


class TestWeeklyMinutes:
    async def test_minutes_per_track_per_week_oldest_first(self, service):
        logged = {date(2026, 11, 30): {2: 180}, date(2026, 12, 7): {1: 20, 2: 40}}
        service._logs.minutes_by_track.side_effect = lambda start, end: logged.get(start.date(), {})

        mondays, rows = await service.weekly_minutes(date(2026, 12, 10), 3)  # a Thursday

        assert mondays == [date(2026, 11, 23), date(2026, 11, 30), date(2026, 12, 7)]
        first = service._logs.minutes_by_track.await_args_list[0].args
        assert first == (datetime(2026, 11, 23), datetime(2026, 11, 30))  # local midnights, end exclusive
        assert rows == [
            {"track_id": 1, "name": "Software Engineering", "share": 150, "minutes": [0, 0, 20]},
            {"track_id": 2, "name": "Guitar", "share": 150, "minutes": [0, 180, 40]},
        ]
