import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.settings.service import SettingService
from app.features.culture.settings.schemas import CultureSettingsRead, CultureSettingsUpdate

logger = logging.getLogger(__name__)

_KEY_PREFIX = "culture."

# Stored as "culture.<field>"; a missing row falls back to the default. An empty text is a value (cleared).
DEFAULTS: dict[str, str | int | bool] = {
    name: field.default for name, field in CultureSettingsRead.model_fields.items()
}


class CultureSettingsService:

    def __init__(self, session: AsyncSession) -> None:
        self._settings = SettingService(session)

    async def get(self) -> CultureSettingsRead:
        stored = await self._settings.list_values(_KEY_PREFIX)
        values: dict[str, str | int | bool] = {}
        for field, default in DEFAULTS.items():
            raw = stored.get(f"{_KEY_PREFIX}{field}")
            if raw is None:
                values[field] = default
            elif isinstance(default, bool):
                values[field] = raw == "1"
            elif isinstance(default, int):
                values[field] = int(raw) if raw else default
            else:
                values[field] = raw
        return CultureSettingsRead(**values)

    async def update(self, data: CultureSettingsUpdate) -> CultureSettingsRead:
        changes = data.model_dump(exclude_unset=True, exclude_none=True)
        for field, value in changes.items():
            stored = ("1" if value else "0") if isinstance(value, bool) else str(value)
            await self._settings.set_value(f"{_KEY_PREFIX}{field}", stored)
        logger.info("Culture settings updated: fields=%s", list(changes))
        return await self.get()
