from pydantic import BaseModel, Field, model_validator

from app.features.core.settings.metadata import setting
from app.features.location.places.constants import PlaceKind
from app.features.travel.checklist.template import SLUG_PATTERN, Anchor

MAX_ITEMS = 50
# Signed: negative = before the anchor, 0 = the anchor day, positive = after it.
_OFFSET_LIMIT = 3650


class ChecklistItemRead(BaseModel):
    anchor: Anchor
    name: str
    title: str
    offset_days: int
    kinds: list[PlaceKind] = []


class ChecklistItemWrite(BaseModel):
    anchor: Anchor
    name: str = Field(pattern=SLUG_PATTERN.pattern, max_length=60)
    offset_days: int = Field(ge=-_OFFSET_LIMIT, le=_OFFSET_LIMIT)
    kinds: list[PlaceKind] = []

    @model_validator(mode="after")
    def _kinds_for_visits_only(self) -> "ChecklistItemWrite":
        self.kinds = list(dict.fromkeys(self.kinds))
        if self.anchor == "visit" and not self.kinds:
            raise ValueError("a visit item needs at least one place kind")
        if self.anchor != "visit" and self.kinds:
            raise ValueError("only visit items take place kinds")
        return self


class ChecklistTemplateRead(BaseModel):
    items: list[ChecklistItemRead]


class ChecklistTemplateUpdate(BaseModel):
    """The whole template: items left out are deleted."""

    items: list[ChecklistItemWrite] = setting(
        "Pre-trip checklist",
        "Each item becomes a task when you press \"Generate checklist\" on a trip, due its days from the trip's start "
        "or end (negative = before). Flight, stay and visit items "
        "become one task each, counted from the departure, check-in or visit; visit items only for their place kinds.",
        widget="checklist", key="checklist", group="Pre-trip checklist", default=..., max_length=MAX_ITEMS,
    )

    @model_validator(mode="after")
    def _unique_names(self) -> "ChecklistTemplateUpdate":
        names = [item.name for item in self.items]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"names must be unique across all groups: {', '.join(duplicates)}")
        return self


class ChecklistGenerated(BaseModel):
    created: list[str]
    skipped: list[str]
