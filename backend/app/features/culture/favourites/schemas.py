from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import Query
from pydantic import BaseModel, Field, field_validator, model_validator

from app.features.culture.constants import (
    EventCategory, FavouriteKind, FavouriteRating, FavouriteSource, FavouriteState,
)

# active = suggested + confirmed
FavouriteStateFilter = Literal["active", "suggested", "confirmed", "removed", "all"]


def _clean_name(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("name cannot be blank")
    return cleaned


def _unique(values: list[str] | None) -> list[str] | None:
    return list(dict.fromkeys(values)) or None if values is not None else None


class FavouriteCreate(BaseModel):
    """A favourite the user (`manual`) or the scout adds. Fields left out keep an existing favourite's values."""

    kind: FavouriteKind
    name: str = Field(max_length=200)
    categories: list[EventCategory] | None = None
    rating: FavouriteRating | None = None
    family: bool | None = None
    source: Literal["manual", "scout"] = "manual"

    _name = field_validator("name")(_clean_name)
    _categories = field_validator("categories")(_unique)

    @model_validator(mode="after")
    def _only_the_user_judges(self) -> "FavouriteCreate":
        if self.source != "manual" and (self.rating not in (None, "like") or self.family):
            raise ValueError("only the user sets love, avoid or family")
        return self


class FavouriteUpdate(BaseModel):
    """The user's own changes; every field optional, an empty `categories` list means any category."""

    name: str | None = Field(default=None, max_length=200)
    kind: FavouriteKind | None = None
    categories: list[EventCategory] | None = None
    rating: FavouriteRating | None = None
    state: FavouriteState | None = None
    family: bool | None = None

    _name = field_validator("name")(_clean_name)
    _categories = field_validator("categories")(_unique)


class FavouriteRead(BaseModel):
    id: int
    kind: FavouriteKind
    name: str
    categories: list[EventCategory] | None
    rating: FavouriteRating
    state: FavouriteState
    family: bool
    source: FavouriteSource
    external_id: str | None
    score: Decimal | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class FavouriteUpsert(BaseModel):
    created: bool
    favourite: FavouriteRead


class FavouriteFilters:
    def __init__(
        self,
        kind: Annotated[FavouriteKind | None, Query()] = None,
        rating: Annotated[FavouriteRating | None, Query()] = None,
        state: Annotated[FavouriteStateFilter, Query(description="active = suggested + confirmed")] = "active",
        category: Annotated[EventCategory | None, Query(description="Applies to this category (or to any)")] = None,
        family: Annotated[bool | None, Query()] = None,
        source: Annotated[FavouriteSource | None, Query()] = None,
        q: Annotated[str | None, Query(description="Part of the name; case and accents ignored")] = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        self.kind = kind
        self.rating = rating
        self.state = state
        self.category = category
        self.family = family
        self.source = source
        self.q = q
        self.limit = limit
        self.offset = offset
