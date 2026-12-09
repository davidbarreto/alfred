import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.settings.service import SettingService
from app.features.study.settings.schemas import (
    DEFAULT_BUSY_DAY_HOURS,
    DEFAULT_DAILY_MAX_MINUTES,
    DEFAULT_LANGUAGE_MINUTES_PER_QUOTA_UNIT,
    DEFAULT_WEEKLY_MINUTES,
    StudySettingsRead,
    StudySettingsUpdate,
)

logger = logging.getLogger(__name__)

_KEY_PREFIX = "study."
# A missing or blank row falls back to the default.
DEFAULTS = {
    "weekly_minutes": DEFAULT_WEEKLY_MINUTES,
    "daily_max_minutes": DEFAULT_DAILY_MAX_MINUTES,
    "busy_day_hours": DEFAULT_BUSY_DAY_HOURS,
    "rest_days": [],
    "language_minutes_per_quota_unit": DEFAULT_LANGUAGE_MINUTES_PER_QUOTA_UNIT,
}
_INT_FIELDS = ("weekly_minutes", "daily_max_minutes")
_FLOAT_FIELDS = ("busy_day_hours", "language_minutes_per_quota_unit")


def _key(field: str) -> str:
    return f"{_KEY_PREFIX}{field}"


class StudySettingsService:

    def __init__(self, session: AsyncSession) -> None:
        self._settings = SettingService(session)

    async def get(self) -> StudySettingsRead:
        raw = {field: await self._settings.get_value(_key(field)) for field in DEFAULTS}
        values: dict = {field: int(raw[field]) if raw[field] else DEFAULTS[field] for field in _INT_FIELDS}
        values.update({field: float(raw[field]) if raw[field] else DEFAULTS[field] for field in _FLOAT_FIELDS})
        values["rest_days"] = json.loads(raw["rest_days"]) if raw["rest_days"] else list(DEFAULTS["rest_days"])
        return StudySettingsRead(**values)

    async def update(self, data: StudySettingsUpdate) -> StudySettingsRead:
        changes = data.model_dump(exclude_unset=True)
        for field, value in changes.items():
            if value is None:
                stored = ""
            elif field == "rest_days":
                stored = json.dumps(value) if value else ""
            else:
                stored = str(value)
            await self._settings.set_value(_key(field), stored)
        logger.info("Study settings updated: fields=%s", list(changes.keys()))
        return await self.get()
