from pydantic import BaseModel, field_validator

from app.features.core.settings.metadata import setting
from app.shared.utils.time_text import WEEKDAYS

DEFAULT_WEEKLY_MINUTES = 300
DEFAULT_DAILY_MAX_MINUTES = 45
DEFAULT_BUSY_DAY_HOURS = 9
DEFAULT_LANGUAGE_MINUTES_PER_QUOTA_UNIT = 1.0


class StudySettingsRead(BaseModel):
    weekly_minutes: int = DEFAULT_WEEKLY_MINUTES
    daily_max_minutes: int = DEFAULT_DAILY_MAX_MINUTES
    busy_day_hours: float = DEFAULT_BUSY_DAY_HOURS
    rest_days: list[str] = []
    language_minutes_per_quota_unit: float = DEFAULT_LANGUAGE_MINUTES_PER_QUOTA_UNIT


class StudySettingsUpdate(BaseModel):
    weekly_minutes: int | None = setting(
        "Weekly study budget",
        "The ceiling for all learning time in a week, language included. Tracks split it between them.",
        unit="min", ge=30, le=3000,
    )
    daily_max_minutes: int | None = setting(
        "Daily session at most", "The daily practice session never goes above this, whatever the deficits.",
        unit="min", ge=5, le=480,
    )
    busy_day_hours: float | None = setting(
        "Busy day from",
        "On a day with more busy time than this (events and work), the session shrinks to one short item.",
        unit="h", ge=1, le=24,
    )
    rest_days: list[str] | None = setting(
        "Rest days", "No practice session and no reminder on these weekdays.", widget="weekdays",
    )
    language_minutes_per_quota_unit: float | None = setting(
        "Language minutes per quota unit",
        "Converts the language daily quota into minutes so it counts against the weekly budget.",
        unit="min", advanced=True, ge=0.1, le=60,
    )

    @field_validator("rest_days")
    @classmethod
    def _rest_days(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        days = [day.strip().lower() for day in value]
        unknown = [day for day in days if day not in WEEKDAYS]
        if unknown:
            raise ValueError(f"expected weekdays among {', '.join(WEEKDAYS)}, got {unknown!r}")
        return [day for day in WEEKDAYS if day in days]
