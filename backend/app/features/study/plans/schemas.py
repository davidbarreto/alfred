from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, TypeAlias

from fastapi import Query
from pydantic import BaseModel, Field, field_validator, model_validator

from app.features.study.scheduling.cadence import InvalidCadenceError, validate_cadence

PlanStatus: TypeAlias = Literal["backlog", "active", "completed", "abandoned"]
PlanPriority: TypeAlias = Literal["low", "medium", "high"]
ItemSourceType: TypeAlias = Literal[
    "cs_tag", "interview_stage", "interview_process", "story_gap", "music_item", "language_tag", "teacher", "manual"
]
ItemKind: TypeAlias = Literal["one_shot", "drill", "maintenance"]
ItemRole: TypeAlias = Literal["warmup", "exercise", "application"]
Comparator: TypeAlias = Literal[">=", "<="]


# Item fields a plan's items are created with (also what the item service copies).
ITEM_CREATE_FIELDS = (
    "description", "url", "material", "position", "kind", "role", "minutes", "cadence_rule", "objective", "target",
    "target_unit", "comparator", "source_type", "source_id", "reason",
)


def item_is_done(kind: str, last_review_at: datetime | None, retired_at: datetime | None) -> bool:
    """A one-shot is done at its first log; a retired item is done; drills and maintenance never finish by logging."""
    return retired_at is not None or (kind == "one_shot" and last_review_at is not None)


class StudyPlanItemCreate(BaseModel):
    description: str = Field(min_length=1)
    url: str | None = None
    material: str | None = None
    position: int = 0
    kind: ItemKind = "one_shot"
    role: ItemRole | None = None
    minutes: int = Field(default=10, ge=1, le=240)
    cadence_rule: str | None = None
    objective: str | None = None
    target: Decimal | None = None
    target_unit: str | None = Field(default=None, max_length=20)
    comparator: Comparator | None = None
    source_type: ItemSourceType = "manual"
    source_id: int | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def check_kind_fields(self) -> "StudyPlanItemCreate":
        if self.kind == "drill":
            if not self.cadence_rule:
                raise ValueError("A drill needs a cadence_rule, e.g. FREQ=DAILY")
            try:
                self.cadence_rule = validate_cadence(self.cadence_rule)
            except InvalidCadenceError as exc:
                raise ValueError(str(exc)) from exc
        elif self.cadence_rule:
            raise ValueError("Only drills have a cadence_rule")
        if self.target is not None and self.comparator is None:
            raise ValueError("A target needs a comparator (>= or <=)")
        return self


class StudyPlanItemUpdate(BaseModel):
    """Fields an advisor or the portal may change; kind changes go through the dedicated actions."""

    description: str | None = Field(default=None, min_length=1)
    url: str | None = None
    material: str | None = None
    position: int | None = None
    role: ItemRole | None = None
    minutes: int | None = Field(default=None, ge=1, le=240)
    cadence_rule: str | None = None
    objective: str | None = None
    target: Decimal | None = None
    target_unit: str | None = Field(default=None, max_length=20)
    comparator: Comparator | None = None
    reason: str | None = None

    @field_validator("cadence_rule")
    @classmethod
    def check_cadence(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return validate_cadence(value)
        except InvalidCadenceError as exc:
            raise ValueError(str(exc)) from exc


class StudyPlanItemRead(BaseModel):
    id: int
    plan_id: int
    unit_id: int | None
    role: str | None
    kind: str
    description: str
    url: str | None
    material: str | None
    position: int
    minutes: int
    cadence_rule: str | None
    objective: str | None
    target: Decimal | None
    target_unit: str | None
    comparator: str | None
    objective_reached_at: datetime | None
    due_at: datetime | None
    last_review_at: datetime | None
    repetitions: int
    lapses: int
    snoozed_until: date | None
    retired_at: datetime | None
    source_type: str
    source_id: int | None
    reason: str | None
    done: bool = False

    model_config = {"from_attributes": True}

    @model_validator(mode="before")
    @classmethod
    def derive_done(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return data
        values = {name: getattr(data, name) for name in cls.model_fields if name != "done"}
        values["done"] = item_is_done(data.kind, data.last_review_at, data.retired_at)
        return values


class StudyPlanCreate(BaseModel):
    track_id: int
    title: str = Field(min_length=1, max_length=255)
    goal: str = Field(min_length=1)
    priority: PlanPriority = "medium"
    tags: list[str] = []
    items: list[StudyPlanItemCreate] = []


class StudyPlanRead(BaseModel):
    id: int
    track_id: int
    title: str
    goal: str
    priority: str
    status: str
    activated_at: datetime | None
    completed_at: datetime | None
    tags: list[str]
    items: list[StudyPlanItemRead]
    fit_note: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("tags", mode="before")
    @classmethod
    def coerce_tags(cls, v: Any) -> list[str]:
        return [item.name if hasattr(item, "name") else item for item in v]


class StudyPlansOverview(BaseModel):
    active: list[StudyPlanRead]
    backlog: list[StudyPlanRead]


class StudyPlanFilters:

    def __init__(
        self,
        status: Annotated[PlanStatus | None, Query()] = None,
        closed: Annotated[bool | None, Query(description="true = completed or abandoned only")] = None,
        track_id: Annotated[int | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> None:
        self.status = status
        self.closed = closed
        self.track_id = track_id
        self.limit = limit
        self.offset = offset
