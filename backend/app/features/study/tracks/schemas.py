from datetime import date, datetime
from typing import Literal, TypeAlias

from pydantic import BaseModel, Field

LevelScale: TypeAlias = Literal["cefr", "grade", "rating"]


class StudyTrackRead(BaseModel):
    id: int
    name: str
    description: str | None
    is_active: bool
    weekly_minutes: int | None
    review_every_days: int
    level_scale: str | None
    paused_until: date | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class StudyTrackCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    weekly_minutes: int | None = Field(default=None, ge=0, le=3000, description="Weekly share; null = even split")
    review_every_days: int = Field(default=7, ge=1, le=365)
    level_scale: LevelScale | None = None


class StudyTrackUpdate(BaseModel):
    """Only the fields sent change; `weekly_minutes: null` goes back to an even split, `paused_until: null` resumes."""

    description: str | None = None
    is_active: bool | None = None
    weekly_minutes: int | None = Field(default=None, ge=0, le=3000)
    review_every_days: int | None = Field(default=None, ge=1, le=365)
    level_scale: LevelScale | None = None
    paused_until: date | None = None


class StudyTrackSkillWrite(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    level: str = Field(min_length=1, max_length=10)
    note: str | None = None


class StudyTrackSkillRead(BaseModel):
    id: int
    track_id: int
    name: str
    level: str
    assessed_at: datetime | None
    note: str | None

    model_config = {"from_attributes": True}


class StudyReviewNoteCreate(BaseModel):
    note: str = Field(min_length=1)


class StudyReviewNoteRead(BaseModel):
    id: int
    track_id: int
    reviewed_at: datetime
    note: str

    model_config = {"from_attributes": True}
