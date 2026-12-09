from datetime import date

from pydantic import BaseModel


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


class StudyTodayRead(BaseModel):
    date: date
    mode: str
    reason: str | None
    minutes: int
    items: list[StudyTodayItem]
    budget: StudyBudgetRead
    review_due: list[str]
    idle_tracks: list[str]
