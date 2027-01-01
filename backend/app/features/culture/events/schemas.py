import datetime as dt
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import Query
from pydantic import BaseModel, Field, field_validator, model_validator

from app.features.culture.constants import EventCategory, EventSource, EventStatus
from app.features.location.cities.schemas import CityRef
from app.shared.utils.timezone import local_timezone

# active = everything but dismissed
EventStatusFilter = Literal["active", "new", "interested", "booked", "dismissed", "all"]
# Of booked events: still to come, past and unanswered ("did you go?"), attended, missed.
EventOutcome = Literal["upcoming", "ask", "attended", "missed"]

_MAX_PRICE = Decimal("100000")


def _clean_line(value: str | None) -> str | None:
    if value is None:
        return None
    return " ".join(value.split()) or None


def _clean_url(value: str | None) -> str | None:
    """The portal links to it, so only web addresses are kept."""
    if value is None or not value.strip():
        return None
    cleaned = value.strip()
    if not cleaned.lower().startswith(("http://", "https://")):
        raise ValueError("url must start with http:// or https://")
    return cleaned


def _names(values: list[str] | None) -> list[str] | None:
    if values is None:
        return None
    return list(dict.fromkeys(name for name in (_clean_line(v) for v in values) if name))


def _local_naive(value: datetime | None) -> datetime | None:
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(local_timezone()).replace(tzinfo=None)


class _EventFields(BaseModel):
    venue_name: str | None = Field(default=None, max_length=200)
    venue_place_id: int | None = None
    start_time: time | None = None
    ends_on: date | None = None
    on_sale_at: datetime | None = None
    book_by: date | None = None
    price_eur: Decimal | None = Field(default=None, ge=0, le=_MAX_PRICE)
    price_seen_on: date | None = None
    url: str | None = None
    reason: str | None = None
    performers: list[str] | None = None

    _venue = field_validator("venue_name")(_clean_line)
    _url = field_validator("url")(_clean_url)
    _performers = field_validator("performers")(_names)
    _on_sale = field_validator("on_sale_at")(_local_naive)


class EventCreate(_EventFields):
    category: EventCategory
    title: str = Field(max_length=200)
    # Left out: the Home place's city.
    city_id: int | None = None
    starts_on: date
    source: EventSource = "manual"
    # booked is an action of its own.
    status: Literal["new", "interested", "dismissed"] = "new"
    dismissed_reason: str | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        cleaned = _clean_line(value)
        if not cleaned:
            raise ValueError("title cannot be blank")
        return cleaned

    @model_validator(mode="after")
    def _run_ends_after_it_starts(self) -> "EventCreate":
        if self.ends_on is not None and self.ends_on < self.starts_on:
            raise ValueError("ends_on cannot be before starts_on")
        return self


class EventUpdate(_EventFields):
    category: EventCategory | None = None
    title: str | None = Field(default=None, max_length=200)
    city_id: int | None = None
    starts_on: date | None = None
    show_grade: int | None = Field(default=None, ge=1, le=5)

    _title = field_validator("title")(_clean_line)


class EventBook(BaseModel):
    """What booking adds to what the event already says."""

    venue_place_id: int | None = None
    venue_name: str | None = Field(default=None, max_length=200)
    # Needed for a run: the performance chosen. (dt.date: the field's name hides the type.)
    date: dt.date | None = None
    start_time: time | None = None
    # The total paid, when known.
    price_eur: Decimal | None = Field(default=None, ge=0, le=_MAX_PRICE)
    # IANA zone of the venue when it differs from the user's (Europe/Madrid).
    timezone: str | None = None

    _venue = field_validator("venue_name")(_clean_line)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str | None) -> str | None:
        if not value or not value.strip():
            return None
        try:
            ZoneInfo(value.strip())
        except (ValueError, KeyError, OSError):
            raise ValueError(f"unknown timezone {value!r}; use a name like Europe/Madrid")
        return value.strip()


class EventDismiss(BaseModel):
    reason: str | None = None


class EventAttend(BaseModel):
    show_grade: int | None = Field(default=None, ge=1, le=5)
    venue_grade: int | None = Field(default=None, ge=1, le=5)


class PerformerRead(BaseModel):
    name: str
    favourite_id: int | None

    model_config = {"from_attributes": True}


class EventRead(BaseModel):
    id: int
    category: EventCategory
    title: str
    city: CityRef
    venue_place_id: int | None
    venue_name: str | None
    starts_on: date
    start_time: time | None
    ends_on: date | None
    on_sale_at: datetime | None
    book_by: date | None
    price_eur: Decimal | None
    price_seen_on: date | None
    url: str | None
    source: EventSource
    reason: str | None
    status: EventStatus
    dismissed_reason: str | None
    show_grade: int | None
    performers: list[PerformerRead]
    # From the visit: the day booked for, how it went, the venue's grade and the trip.
    visit_id: int | None = None
    visit_date: date | None = None
    visit_time: time | None = None
    outcome: EventOutcome | None = None
    venue_grade: int | None = None
    trip_id: int | None = None
    trip_name: str | None = None
    activity_log_id: int | None
    created_at: datetime
    updated_at: datetime


class EventUpsert(BaseModel):
    created: bool
    event: EventRead


class EventActionResult(BaseModel):
    event: EventRead
    # Calendar events overlapping the show: a warning, nothing is refused.
    clashes: list[str] = []


class EventFilters:
    def __init__(
        self,
        status: Annotated[EventStatusFilter, Query(description="active = all but dismissed")] = "all",
        category: Annotated[EventCategory | None, Query()] = None,
        city_id: Annotated[int | None, Query()] = None,
        city: Annotated[str | None, Query(description="City name, case ignored")] = None,
        date_from: Annotated[date | None, Query(description="Still running on or after this day")] = None,
        date_to: Annotated[date | None, Query(description="Starting on or before this day")] = None,
        outcome: Annotated[EventOutcome | None, Query(description="Of booked events")] = None,
        past: Annotated[bool | None, Query(description="false = not over yet, true = over")] = None,
        on_sale_soon: Annotated[bool, Query(description="Tickets not on sale yet, soonest first")] = False,
        newest_first: Annotated[bool, Query()] = False,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        self.status = status
        self.category = category
        self.city_id = city_id
        self.city = city
        self.date_from = date_from
        self.date_to = date_to
        self.outcome = outcome
        self.past = past
        self.on_sale_soon = on_sale_soon
        self.newest_first = newest_first
        self.limit = limit
        self.offset = offset
