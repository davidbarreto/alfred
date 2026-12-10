from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, TypeAlias

from fastapi import Query
from pydantic import BaseModel, Field, field_validator, model_validator

from app.features.music.theory.blocks import fenced_blocks
from app.features.music.theory.generator import render as render_theory
from app.features.music.theory.notes import TheorySpecError
from app.features.study.scheduling.cadence import InvalidCadenceError, validate_cadence

PlanStatus: TypeAlias = Literal["backlog", "active", "completed", "abandoned"]
PlanPriority: TypeAlias = Literal["low", "medium", "high"]
ItemSourceType: TypeAlias = Literal[
    "cs_tag", "interview_stage", "interview_process", "story_gap", "music_item", "language_tag", "teacher", "manual"
]
ItemKind: TypeAlias = Literal["one_shot", "drill", "maintenance"]
ItemRole: TypeAlias = Literal["warmup", "exercise", "application"]
ScoreSource: TypeAlias = Literal["file", "alphatex", "theory"]
Comparator: TypeAlias = Literal[">=", "<="]


# Item fields a plan's items are created with (also what the item service copies).
ITEM_CREATE_FIELDS = (
    "unit_id", "description", "url", "material", "position", "kind", "role", "minutes", "cadence_rule", "objective", "target",
    "target_unit", "comparator", "source_type", "source_id", "reason",
)


def item_is_done(kind: str, last_review_at: datetime | None, retired_at: datetime | None) -> bool:
    """A one-shot is done at its first log; a retired item is done; drills and maintenance never finish by logging."""
    return retired_at is not None or (kind == "one_shot" and last_review_at is not None)


def score_source(score_file: str | None, material: str | None) -> str | None:
    """Where an item's score comes from, first match wins: an uploaded file, an ```alphatex block, a ```theory block."""
    if score_file:
        return "file"
    if fenced_blocks(material, "alphatex"):
        return "alphatex"
    if fenced_blocks(material, "theory"):
        return "theory"
    return None


def check_theory_blocks(material: str | None) -> str | None:
    """Every ```theory block in an item's material must render, so a bad spec is refused when written."""
    for index, block in enumerate(fenced_blocks(material, "theory"), start=1):
        try:
            render_theory(block)
        except TheorySpecError as exc:
            raise ValueError(f"theory block {index}: {exc}") from exc
    return material


def completion_suggested(status: str, units: list, items: list) -> bool:
    """Whether the page should ask "goal looks reached, complete this plan?".

    A path: every unit is done. A plain plan: nothing is left open (no unlogged one-shot, no drill still chasing its
    objective) and at least one item was finished by practice (a logged one-shot or a reached objective).
    """
    if status != "active":
        return False
    if units:
        return all(unit.status == "done" for unit in units)
    live = [item for item in items if item.retired_at is None]
    if any(item.kind == "drill" or (item.kind == "one_shot" and item.last_review_at is None) for item in live):
        return False
    return any(
        item.objective_reached_at is not None or item_is_done(item.kind, item.last_review_at, None) for item in live
    )


class StudyPlanItemCreate(BaseModel):
    unit_id: int | None = Field(default=None, description="The path unit it belongs to; null = the whole plan")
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

    @field_validator("material")
    @classmethod
    def check_material(cls, value: str | None) -> str | None:
        return check_theory_blocks(value)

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

    unit_id: int | None = Field(default=None, description="Move to another unit of the same plan; null = path-wide")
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

    @field_validator("material")
    @classmethod
    def check_material(cls, value: str | None) -> str | None:
        return check_theory_blocks(value)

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
    score: ScoreSource | None = None

    model_config = {"from_attributes": True}

    @model_validator(mode="before")
    @classmethod
    def derive_done(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return data
        values = {name: getattr(data, name) for name in cls.model_fields if name not in ("done", "score")}
        values["done"] = item_is_done(data.kind, data.last_review_at, data.retired_at)
        values["score"] = score_source(data.score_file, data.material)
        return values


UnitStatus: TypeAlias = Literal["locked", "current", "done"]


class StudyPlanUnitRead(BaseModel):
    id: int
    plan_id: int
    position: int
    title: str
    concept: str | None
    material: str | None
    objective: str
    status: UnitStatus
    started_at: datetime | None
    done_at: datetime | None

    model_config = {"from_attributes": True}


class StudyPlanUpdate(BaseModel):
    """Only the fields sent change; title and goal can change but never be cleared."""

    title: str | None = Field(default=None, min_length=1, max_length=255)
    goal: str | None = Field(default=None, min_length=1)
    priority: PlanPriority | None = None
    tags: list[str] | None = Field(default=None, description="Replaces the plan's tags")


class StudyPlanCreate(BaseModel):
    track_id: int
    title: str = Field(min_length=1, max_length=255)
    goal: str = Field(min_length=1)
    priority: PlanPriority = "medium"
    tags: list[str] = []
    items: list[StudyPlanItemCreate] = []

    @model_validator(mode="after")
    def check_no_units(self) -> "StudyPlanCreate":
        if any(item.unit_id is not None for item in self.items):
            raise ValueError("A new plan has no units yet: create a path with POST /study/paths")
        return self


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
    units: list[StudyPlanUnitRead] = []
    completion_suggested: bool = False
    fit_note: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("tags", mode="before")
    @classmethod
    def coerce_tags(cls, v: Any) -> list[str]:
        return [item.name if hasattr(item, "name") else item for item in v]

    @model_validator(mode="after")
    def derive_completion(self) -> "StudyPlanRead":
        self.completion_suggested = completion_suggested(self.status, self.units, self.items)
        return self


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
