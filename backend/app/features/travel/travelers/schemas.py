from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.features.travel.constants import TRAVELER_NEEDS, TravelerNeed


def _ordered(needs: list[str]) -> list[str]:
    """Without repeats, in the fixed order."""
    return [n for n in TRAVELER_NEEDS if n in needs]


class _TravelerFields(BaseModel):
    age: int | None = Field(default=None, ge=0, le=120)
    birth_year: int | None = Field(default=None, ge=1900, le=2100)

    @model_validator(mode="after")
    def _age_or_birth_year(self):
        if self.age is not None and self.birth_year is not None:
            raise ValueError("Give age or birth_year, not both")
        return self


class TravelerCreate(_TravelerFields):
    trip_id: int
    label: str = Field(min_length=1, max_length=100)
    needs: list[TravelerNeed] = []

    @field_validator("label")
    @classmethod
    def _strip(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("label cannot be empty")
        return value.strip()

    @field_validator("needs")
    @classmethod
    def _needs(cls, value: list[str]) -> list[str]:
        return _ordered(value)


class TravelerUpdate(_TravelerFields):
    """Sending age (or birth_year) replaces the other one; null clears it. Sending needs replaces the list."""

    label: str | None = Field(default=None, min_length=1, max_length=100)
    needs: list[TravelerNeed] | None = None

    @field_validator("label")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("label cannot be empty")
        return value.strip() if value else value

    @field_validator("needs")
    @classmethod
    def _needs(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _ordered(value)


class TravelerRead(BaseModel):
    id: int
    trip_id: int
    label: str
    age: int | None
    birth_year: int | None
    # The age on the trip's start date: `age` as given, or worked out from `birth_year`; null when neither is known.
    age_on_trip: int | None = None
    needs: list[TravelerNeed]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


def age_on_trip(age: int | None, birth_year: int | None, start: date) -> int | None:
    """Age on the trip's start date: a stated age as is, else the start year minus the birth year (never below 0)."""
    if birth_year is not None:
        return max(start.year - birth_year, 0)
    return age
