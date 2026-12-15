from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import Query
from pydantic import BaseModel, Field, field_validator, model_validator

from app.features.location.cities.schemas import CityRef
from app.features.travel.constants import (
    IdeaSeason, IdeaSource, IdeaStatus, IdeaStatusUpdate, IdeaStrategy, PriceSource,
)
from app.features.travel.profile.schemas import ProfilePerson
from app.features.travel.tags.schemas import normalize_tags

IdeaStatusFilter = Literal["active", "idea", "shortlisted", "booked", "dropped", "all"]
_MONEY = {"ge": 0, "le": 1_000_000, "decimal_places": 2}


class _IdeaFields(BaseModel):
    region: str | None = Field(default=None, max_length=100)
    window_start: date | None = None
    window_end: date | None = None
    nights_min: int | None = Field(default=None, ge=1, le=365)
    nights_max: int | None = Field(default=None, ge=1, le=365)
    season: IdeaSeason | None = None
    year: int | None = Field(default=None, ge=2000, le=2200)
    strategy: IdeaStrategy = "plan"
    target_price_eur: Decimal | None = Field(default=None, **_MONEY)
    target_discount_pct: int | None = Field(default=None, ge=1, le=90)
    travelers: str | None = None
    budget_eur: Decimal | None = Field(default=None, **_MONEY)
    estimated_cost_eur: Decimal | None = Field(default=None, **_MONEY)
    estimate_breakdown: str | None = None
    estimated_on: date | None = None
    notes: str | None = None
    # Overrides of the travel profile; null = use the profile's value.
    airports: str | None = Field(default=None, max_length=100)
    max_flight_hours: int | None = Field(default=None, ge=0, le=30)
    direct_only: bool | None = None
    likes: str | None = None
    dislikes: str | None = None
    profile_notes: str | None = None


class IdeaCreate(_IdeaFields):
    title: str = Field(min_length=1, max_length=200)
    city_ids: list[int] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    source: IdeaSource = "advisor"

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, tags: list[str]) -> list[str]:
        return normalize_tags(tags) or []

    @field_validator("city_ids")
    @classmethod
    def _unique_cities(cls, ids: list[int]) -> list[int]:
        return list(dict.fromkeys(ids))

    @model_validator(mode="after")
    def _consistent(self) -> "IdeaCreate":
        _check_window_and_nights(self.window_start, self.window_end, self.nights_min, self.nights_max)
        return self


class IdeaUpdate(BaseModel):
    """Every field optional; an explicit null clears a nullable one. Booking goes through `book`, not `status`."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    status: IdeaStatusUpdate | None = None
    dropped_reason: str | None = None
    region: str | None = Field(default=None, max_length=100)
    city_ids: list[int] | None = None
    window_start: date | None = None
    window_end: date | None = None
    nights_min: int | None = Field(default=None, ge=1, le=365)
    nights_max: int | None = Field(default=None, ge=1, le=365)
    season: IdeaSeason | None = None
    year: int | None = Field(default=None, ge=2000, le=2200)
    strategy: IdeaStrategy | None = None
    target_price_eur: Decimal | None = Field(default=None, **_MONEY)
    target_discount_pct: int | None = Field(default=None, ge=1, le=90)
    travelers: str | None = None
    budget_eur: Decimal | None = Field(default=None, **_MONEY)
    estimated_cost_eur: Decimal | None = Field(default=None, **_MONEY)
    estimate_breakdown: str | None = None
    estimated_on: date | None = None
    notes: str | None = None
    tags: list[str] | None = None
    airports: str | None = Field(default=None, max_length=100)
    max_flight_hours: int | None = Field(default=None, ge=0, le=30)
    direct_only: bool | None = None
    likes: str | None = None
    dislikes: str | None = None
    profile_notes: str | None = None

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, tags: list[str] | None) -> list[str] | None:
        return normalize_tags(tags)

    @field_validator("city_ids")
    @classmethod
    def _unique_cities(cls, ids: list[int] | None) -> list[int] | None:
        return None if ids is None else list(dict.fromkeys(ids))


class IdeaBook(BaseModel):
    trip_id: int


def _check_window_and_nights(start: date | None, end: date | None, low: int | None, high: int | None) -> None:
    if (start is None) != (end is None):
        raise ValueError("window_start and window_end go together")
    if start is not None and end < start:
        raise ValueError("window_end cannot be before window_start")
    if low is not None and high is not None and high < low:
        raise ValueError("nights_max cannot be below nights_min")


class PriceCreate(BaseModel):
    observed_on: date | None = None
    depart_date: date | None = None
    return_date: date | None = None
    city_id: int | None = None
    flights_eur: Decimal | None = Field(default=None, **_MONEY)
    stay_eur: Decimal | None = Field(default=None, **_MONEY)
    other_eur: Decimal | None = Field(default=None, **_MONEY)
    source: PriceSource = "user"
    url: str | None = None
    note: str | None = None

    @field_validator("url")
    @classmethod
    def _http(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.lower().startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> "PriceCreate":
        if self.flights_eur is None and self.stay_eur is None and self.other_eur is None:
            raise ValueError("a price needs at least one of flights_eur, stay_eur, other_eur")
        if self.depart_date and self.return_date and self.return_date < self.depart_date:
            raise ValueError("return_date cannot be before depart_date")
        return self


class PriceRead(BaseModel):
    id: int
    idea_id: int
    observed_on: date
    depart_date: date | None
    return_date: date | None
    nights: int | None = None
    city_id: int | None
    flights_eur: Decimal | None
    stay_eur: Decimal | None
    other_eur: Decimal | None
    total_eur: Decimal
    source: str
    url: str | None
    note: str | None
    created_at: datetime

    model_config = {"from_attributes": True}

    @model_validator(mode="after")
    def _nights(self) -> "PriceRead":
        if self.depart_date and self.return_date:
            self.nights = (self.return_date - self.depart_date).days
        return self


class PriceFigures(BaseModel):
    count: int
    lowest: PriceRead | None = None
    latest: PriceRead | None = None
    # The median of comparable observations (same parts, nights and month); none until there are enough.
    normal_eur: Decimal | None = None
    normal_basis_count: int = 0
    normal_enough: bool = False
    latest_vs_normal_pct: Decimal | None = None
    # Null when the idea has no target.
    target_met: bool | None = None
    notes: list[str] = []


class ProfileValue(BaseModel):
    value: Any
    # Where the value comes from: the idea's own override or the travel profile's default.
    source: Literal["idea", "profile"]


class EffectiveProfile(BaseModel):
    """The idea's view of the travel profile: each default, or the idea's override of it."""

    airports: ProfileValue
    max_flight_hours: ProfileValue
    direct_only: ProfileValue
    likes: ProfileValue
    dislikes: ProfileValue
    notes: ProfileValue
    # The profile's people named in the idea's travelers text, with their age on the window start (else today).
    travelers: list[ProfilePerson] = []
    with_kids: bool = False


class IdeaRead(BaseModel):
    id: int
    title: str
    status: IdeaStatus
    dropped_reason: str | None
    region: str | None
    cities: list[CityRef]
    window_start: date | None
    window_end: date | None
    nights_min: int | None
    nights_max: int | None
    season: str | None
    year: int | None
    strategy: IdeaStrategy
    target_price_eur: Decimal | None
    target_discount_pct: int | None
    travelers: str | None
    budget_eur: Decimal | None
    estimated_cost_eur: Decimal | None
    estimate_breakdown: str | None
    estimated_on: date | None
    notes: str | None
    source: IdeaSource
    trip_id: int | None
    tags: list[str]
    airports: str | None
    max_flight_hours: int | None
    direct_only: bool | None
    likes: str | None
    dislikes: str | None
    profile_notes: str | None
    created_at: datetime
    updated_at: datetime
    figures: PriceFigures | None = None

    model_config = {"from_attributes": True}

    @field_validator("tags", mode="before")
    @classmethod
    def _tag_names(cls, value: Any) -> list[str]:
        return [getattr(tag, "name", tag) for tag in value]


class IdeaDetail(IdeaRead):
    effective_profile: EffectiveProfile | None = None
    prices: list[PriceRead] = []


class IdeaFilters:
    def __init__(
        self,
        status: Annotated[IdeaStatusFilter, Query(description="active = idea + shortlisted (default)")] = "active",
        strategy: Annotated[IdeaStrategy | None, Query()] = None,
        season: Annotated[IdeaSeason | None, Query()] = None,
        year: Annotated[int | None, Query()] = None,
        city: Annotated[int | None, Query(description="A city id among the idea's candidates")] = None,
        tag: Annotated[list[str] | None, Query(description="Idea must carry every given tag")] = None,
        target_met: Annotated[bool | None, Query(description="Ideas whose latest price meets (or not) their target")] = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        self.status = status
        self.strategy = strategy
        self.season = season
        self.year = year
        self.city = city
        self.tag = tag
        self.target_met = target_met
        self.limit = limit
        self.offset = offset
