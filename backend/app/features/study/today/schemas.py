from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class StudyTodayItem(BaseModel):
    item_id: int
    plan_id: int
    plan_title: str
    track_id: int
    track_name: str
    description: str
    url: str | None
    kind: str
    role: str | None
    minutes: int
    objective: str | None
    target: Decimal | None = None
    target_unit: str | None = None
    material: str | None = None
    score: str | None = Field(default=None, description="file, alphatex, theory or null (GET /study/items/{id}/score)")
    unit_title: str | None = None
    unit_concept: str | None = None
    extra: bool = Field(default=False, description="Track tab only: beyond the daily slot, offered if there is time")


class StudyTrackBudgetRead(BaseModel):
    track_id: int
    name: str
    share: int
    logged: int
    committed: int
    deficit: int
    paused: bool
    idle: bool


class StudyBudgetRead(BaseModel):
    week_start: date
    weekly_minutes: int
    logged: int
    committed: int
    tracks: list[StudyTrackBudgetRead]


class StudyTrackWeeksRead(BaseModel):
    track_id: int
    name: str
    share: int = Field(description="The track's weekly share today (past shares are not kept)")
    minutes: list[int] = Field(description="Minutes logged per week, aligned with `weeks`")
    weeks_over: int = Field(description="Weeks in the range whose minutes passed the share")


class StudyBudgetHistoryRead(BaseModel):
    """Minutes logged per active track per Monday-based week, oldest first, the current week last."""

    weeks: list[date]
    tracks: list[StudyTrackWeeksRead]


class StudyTodayRead(BaseModel):
    """The day's session; with `track_id`, that track's session sized to its daily slot (the session page's tab)."""

    date: date
    track_id: int | None = None
    slot_minutes: int | None = None
    mode: str
    reason: str | None
    minutes: int
    items: list[StudyTodayItem]
    budget: StudyBudgetRead
    review_due: list[str]
    idle_tracks: list[str]
