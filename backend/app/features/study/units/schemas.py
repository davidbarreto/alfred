from pydantic import BaseModel, Field, model_validator

from app.features.study.plans.schemas import StudyPlanCreate, StudyPlanItemCreate, StudyPlanItemRead, StudyPlanUnitRead


class StudyUnitCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    concept: str | None = Field(default=None, description="Short explanation of the unit's concept (markdown)")
    material: str | None = Field(default=None, description="Notation, links, instructions (markdown)")
    objective: str = Field(min_length=1, description="What passing the unit means")
    position: int | None = Field(
        default=None, ge=0, description="Index in the path's unit order (0 = first); null = at the end. Only after the current unit"
    )
    items: list[StudyPlanItemCreate] = []

    @model_validator(mode="after")
    def check_items(self) -> "StudyUnitCreate":
        if any(item.unit_id is not None for item in self.items):
            raise ValueError("A unit's items belong to that unit: leave their unit_id out")
        return self


class StudyUnitUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    concept: str | None = None
    material: str | None = None
    objective: str | None = Field(default=None, min_length=1)


class StudyUnitReorder(BaseModel):
    unit_ids: list[int] = Field(min_length=1, description="Every locked unit of the plan, once, in the new order")


class StudyUnitWithItemsRead(StudyPlanUnitRead):
    items: list[StudyPlanItemRead] = []


class StudyPathCreate(StudyPlanCreate):
    """A plan built as a path: ordered units (each with its items) plus path-wide `items` active in every unit."""

    units: list[StudyUnitCreate] = Field(min_length=1)
