from datetime import date, datetime, time
from typing import Annotated, Literal

from fastapi import Query
from pydantic import BaseModel, Field, computed_field, model_validator

from app.features.location.cities.schemas import CityRef
from app.features.location.places.constants import PlaceKind
from app.features.location.places.schemas import PlaceDemands
from app.features.travel.constants import VisitStatus
from app.shared.utils.links import place_maps_url


class VisitCreate(BaseModel):
    place_id: int
    trip_id: int | None = None
    status: VisitStatus = "planned"
    visit_date: date | None = None
    visit_time: time | None = None
    notes: str | None = None
    grade: int | None = Field(default=None, ge=1, le=5)
    # An existing calendar event to link; Alfred then moves its start/end and location with the visit.
    calendar_event_id: int | None = None
    # With no trip_id: put the visit in the one trip running on visit_date that includes the place's city, if any.
    trip_from_date: bool = False

    @model_validator(mode="after")
    def _grade_needs_a_done_visit(self) -> "VisitCreate":
        if self.grade is not None and self.status != "visited":
            raise ValueError("Only a visited visit can be graded")
        return self


class VisitUpdate(BaseModel):
    place_id: int | None = None
    trip_id: int | None = None
    status: VisitStatus | None = None
    visit_date: date | None = None
    visit_time: time | None = None
    notes: str | None = None
    grade: int | None = Field(default=None, ge=1, le=5)
    # Set to link an existing event, null to unlink (the event itself is kept).
    calendar_event_id: int | None = None


class VisitPlace(PlaceDemands):
    """The slice of a place a visit row needs, with what it demands of visitors (unknown stays null)."""

    id: int
    kind: PlaceKind
    name: str
    city: CityRef
    maps_url: str | None
    latitude: float | None
    longitude: float | None

    model_config = {"from_attributes": True}

    @computed_field
    @property
    def maps_link(self) -> str:
        return place_maps_url(self.name, self.city.name, self.maps_url, self.latitude, self.longitude)


class VisitRead(BaseModel):
    id: int
    place_id: int
    place: VisitPlace
    trip_id: int | None
    trip_name: str | None
    status: VisitStatus
    visit_date: date | None
    visit_time: time | None
    notes: str | None
    grade: int | None
    calendar_event_id: int | None = None
    # The culture event booked for this visit, on the trip page.
    show_title: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class VisitEventAction(BaseModel):
    action: Literal["create", "update_event", "update_visit"]


class VisitMove(BaseModel):
    """Move a trip's planned visits from one day to another (e.g. away from a rainy day)."""

    from_date: date
    to_date: date
    # Only these visits (they must be planned and on from_date); omit to move all of them.
    visit_ids: list[int] | None = None
    # Only visits at places carrying this travel tag, e.g. "Outdoor".
    only_tag: str | None = None


class VisitMoveResult(BaseModel):
    moved: list[int]
    # Visits that could not be moved (the reason is logged); they keep their old day.
    failed: list[int]


class VisitFilters:
    def __init__(
        self,
        trip_id: Annotated[int | None, Query()] = None,
        place_id: Annotated[int | None, Query()] = None,
        status: Annotated[VisitStatus | None, Query()] = None,
        date_from: Annotated[date | None, Query()] = None,
        date_to: Annotated[date | None, Query()] = None,
        no_trip: Annotated[bool, Query(description="Only visits that belong to no trip")] = False,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        self.trip_id = trip_id
        self.place_id = place_id
        self.status = status
        self.date_from = date_from
        self.date_to = date_to
        self.no_trip = no_trip
        self.limit = limit
        self.offset = offset
