from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class StudyLogCreate(BaseModel):
    """One practice session. Everything is optional: minutes default to the item's, done_at to now."""

    done_at: datetime | None = Field(default=None, description="Local time; may be backdated, never in the future")
    minutes: int | None = Field(default=None, ge=1, le=480)
    value: Decimal | None = None
    rating: int | None = Field(default=None, ge=1, le=4, description="1 Again, 2 Hard, 3 Good, 4 Easy")
    note: str | None = None


class StudyLogRead(BaseModel):
    id: int
    item_id: int
    done_at: datetime
    minutes: int | None
    value: Decimal | None
    rating: int | None
    source: str
    note: str | None

    model_config = {"from_attributes": True}


class StudyLogEntryRead(BaseModel):
    """A log row with where it belongs, for the practice log page."""

    id: int
    item_id: int
    item_description: str
    plan_id: int
    plan_title: str
    track_id: int
    track_name: str
    done_at: datetime
    minutes: int
    value: Decimal | None
    rating: int | None
    source: str
    note: str | None
