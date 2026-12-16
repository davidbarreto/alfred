"""Pure functions: a trip's chronological timeline and its gap warnings. No DB or IO."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from typing import Literal

from pydantic import BaseModel

from app.features.location.cities.schemas import CityRef
from app.features.travel.constants import VisitStatus
from app.features.travel.legs.schemas import LegRead
from app.shared.utils.links import maps_directions_url, maps_search_url, place_maps_url
from app.features.travel.places.schemas import TravelPlaceRead
from app.features.travel.settings_schemas import DEFAULT_LONG_WAIT_HOURS, DEFAULT_TIGHT_CONNECTION_MIN
from app.features.travel.stays.schemas import StayRead
from app.features.travel.visits.schemas import VisitRead
from app.features.travel.zones import to_local, to_utc
from app.shared.utils.timezone import local_timezone

# How far from check-in a leg is still considered "the arrival for that stay".
ARRIVAL_WINDOW = timedelta(hours=24)

TimelineKind = Literal["leg", "arrival", "check_in", "check_out", "leave_home", "visit"]
WarningKind = Literal[
    "long_wait_before_check_in", "tight_connection", "arrives_after_check_out", "overlapping_legs",
    "uncovered_night", "no_return_leg",
    "visit_before_arrival", "visit_after_departure", "visit_overlaps_leg", "visit_without_stay", "too_many_visits",
    "no_calendar_event", "linked_event_mismatch", "linked_event_not_updated", "leg_not_paid", "outside_trip_dates",
    "broken_leg_chain", "overlapping_stays", "stay_not_paid", "no_booking_reference", "visits_overlap", "checklist_not_generated",
    "visit_age_restricted", "visit_not_step_free", "visit_no_stroller", "visit_high_effort", "visit_weather_exposed", "day_effort_high",
]


class TimelineItem(BaseModel):
    kind: TimelineKind
    at: datetime
    local: datetime
    timezone: str
    title: str
    subtitle: str | None = None
    ref_id: int
    links: dict[str, str] = {}
    # Airport transfer this row is about (where it goes), shown above its Maps links.
    transfer_label: str | None = None
    # Hours this row's zone is ahead of (+) or behind (-) home, e.g. "+1h"; None when the same as home.
    home_offset: str | None = None
    # One-line advice on arrival rows when the difference is large.
    sleep_hint: str | None = None
    # Messages of the trip warnings that point at this row, so the portal can highlight it.
    warnings: list[str] = []
    # Where the row happens (a departure: where it leaves from); None when the city is not known.
    city: CityRef | None = None
    # Departures only: where the leg goes, so a city view shows the way in too.
    to_city: CityRef | None = None
    booking_ref: str | None = None
    address: str | None = None
    # Visit rows only. An untimed visit sits at the end of its day, with `timed` false.
    status: VisitStatus | None = None
    grade: int | None = None
    timed: bool = True


class TripWarning(BaseModel):
    kind: WarningKind
    message: str
    leg_id: int | None = None
    stay_id: int | None = None
    visit_id: int | None = None
    # "blocker": the visit cannot work for someone going; "warning": worth a look.
    severity: Literal["blocker", "warning"] = "warning"
    # Day-level warnings (day_effort_high) point at a date instead of a visit.
    day: date | None = None


def _same_place(name: str | None, city: str | None) -> bool:
    if not name or not city:
        return False
    a, b = name.strip().lower(), city.strip().lower()
    return bool(a) and bool(b) and (a in b or b in a)


def _end_at_city(end_text: str, end_city_id: int | None, place: TravelPlaceRead) -> bool:
    """Whether a leg end is in the place's city: by city when the end has one, else by the terminal text."""
    if end_city_id is not None:
        return end_city_id == place.city.id
    return _same_place(end_text, place.city.name)


# From this many hours of difference an arrival row gets a sleep hint.
SLEEP_HINT_HOURS = 3


def _offset_hours(instant: datetime, zone: str, home: ZoneInfo) -> float:
    delta = instant.astimezone(ZoneInfo(zone)).utcoffset() - instant.astimezone(home).utcoffset()  # type: ignore[operator]
    return delta.total_seconds() / 3600


def _format_offset(hours: float) -> str:
    whole = f"{abs(hours):g}"
    return f"{'+' if hours > 0 else '-'}{whole}h"


def _add_home_offsets(items: list["TimelineItem"], home: ZoneInfo) -> None:
    for item in items:
        hours = _offset_hours(item.at, item.timezone, home)
        if hours == 0:
            continue
        item.home_offset = _format_offset(hours)
        if item.kind == "arrival" and abs(hours) >= SLEEP_HINT_HOURS:
            direction = "ahead of" if hours > 0 else "behind"
            item.sleep_hint = f"{item.home_offset} {direction} home: expect jet lag, try to sleep on local time"


def _hours(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest:02d} min" if hours else f"{rest} min"


TERMINAL_MODES = ("flight", "train")


def terminal_query(mode: str, code: str | None, name: str) -> str:
    """What to search on Maps for the place a leg departs from or arrives at: an airport by its code, a station by its name."""
    if mode == "train":
        return name if "station" in name.lower() else f"{name} train station"
    return f"{code} airport" if code else f"{name} airport"


def _lodging(place: TravelPlaceRead) -> str:
    """What to type into Maps for a stay: the address or coordinates when known, else name + city."""
    if place.latitude is not None and place.longitude is not None:
        return f"{place.latitude},{place.longitude}"
    return " ".join(p for p in (place.name, place.address or place.city.name) if p)


def _transfer_links(origin: str, destination: str) -> dict[str, str]:
    """The options to compare in Maps for one transfer: public transport, taxi/car and walking."""
    return {
        "directions": maps_directions_url(origin, destination, "transit"),
        "drive": maps_directions_url(origin, destination, "driving"),
        "walk": maps_directions_url(origin, destination, "walking"),
    }


def _stay_before(leg: LegRead, stays: list[StayRead]) -> StayRead | None:
    """The stay in the leg's origin city the traveler is leaving from (the latest one begun by departure)."""
    started = [s for s in stays if _end_at_city(leg.origin, leg.origin_city.id if leg.origin_city else None, s.place) and s.check_in_at <= leg.departs_at]
    return max(started, key=lambda s: s.check_in_at, default=None)


def _stay_after(leg: LegRead, stays: list[StayRead]) -> StayRead | None:
    """The stay in the leg's destination city the traveler is heading to (the first check-in near arrival)."""
    near = [
        s for s in stays
        if _end_at_city(leg.destination, leg.destination_city.id if leg.destination_city else None, s.place) and timedelta(hours=-1) <= s.check_in_at - leg.arrives_at <= ARRIVAL_WINDOW
    ]
    if near:
        return min(near, key=lambda s: s.check_in_at)
    # Checking in more than a day later still means heading to that hotel: the first stay there that is not over yet.
    later = [s for s in stays if _end_at_city(leg.destination, leg.destination_city.id if leg.destination_city else None, s.place) and s.check_out_at > leg.arrives_at]
    return min(later, key=lambda s: s.check_in_at, default=None)


def _food_links(near: str) -> dict[str, str]:
    return {"cafes": maps_search_url(f"cafe near {near}"), "restaurants": maps_search_url(f"restaurants near {near}")}


def _leg_item(leg: LegRead, stays: list[StayRead], home_address: str | None, is_first: bool) -> TimelineItem:
    links: dict[str, str] = {}
    label = None
    if leg.mode in TERMINAL_MODES:
        # Getting to the airport or station: from the hotel the traveler is leaving, or from home on the first leg.
        airport = terminal_query(leg.mode, leg.origin_code, leg.origin)
        links.update(_food_links(airport))
        stay = _stay_before(leg, stays)
        if stay is not None:
            links.update(_transfer_links(_lodging(stay.place), airport))
            label = f"{stay.place.name} \u2192 {airport}"
        elif is_first and home_address:
            links.update(_transfer_links(home_address, airport))
            label = f"Home \u2192 {airport}"
    else:
        links.update(_transfer_links(leg.origin, leg.destination))
    if leg.check_flight_url:
        links["check_flight"] = leg.check_flight_url
    ident = " ".join(part for part in (leg.carrier, leg.number) if part)
    return TimelineItem(
        kind="leg", at=leg.departs_at, local=leg.departs_local, timezone=leg.departs_tz,
        title=f"{leg.origin} \u2192 {leg.destination}", subtitle=" \u00b7 ".join(p for p in (leg.mode, ident) if p),
        ref_id=leg.id, links=links, transfer_label=label,
        city=leg.origin_city, to_city=leg.destination_city, booking_ref=leg.booking_ref,
    )


def _arrival_item(leg: LegRead, stays: list[StayRead]) -> TimelineItem:
    # A flight lands at an airport and a train at a station: show the area around it, not the whole city.
    terminal = leg.mode in TERMINAL_MODES
    airport = terminal_query(leg.mode, leg.destination_code, leg.destination)
    links = {"map": maps_search_url(airport if terminal else leg.destination)}
    if terminal:
        links.update(_food_links(airport))
    label = None
    stay = _stay_after(leg, stays) if terminal else None
    if stay is not None:
        links.update(_transfer_links(airport, _lodging(stay.place)))
        label = f"{airport} \u2192 {stay.place.name}"
    return TimelineItem(
        kind="arrival", at=leg.arrives_at, local=leg.arrives_local, timezone=leg.arrives_tz,
        title=f"Arrive: {leg.destination}", subtitle=f"{leg.origin} \u2192 {leg.destination}", ref_id=leg.id,
        links=links, transfer_label=label,
        city=leg.destination_city, booking_ref=leg.booking_ref,
    )


def _stay_items(stay: StayRead) -> list[TimelineItem]:
    place = stay.place
    near = " ".join(p for p in (place.name, place.city.name) if p)
    links = {
        "map": place_maps_url(place.name, place.city.name, place.maps_url, place.latitude, place.longitude),
        **_food_links(near),
        "luggage": maps_search_url(f"luggage storage near {near}"),
        "pharmacy": maps_search_url(f"pharmacy near {near}"),
        "supermarket": maps_search_url(f"supermarket near {near}"),
        "atm": maps_search_url(f"ATM near {near}"),
    }
    details = {"city": place.city, "booking_ref": stay.booking_ref, "address": place.address}
    return [
        TimelineItem(
            kind="check_in", at=stay.check_in_at, local=stay.check_in_local, timezone=stay.timezone,
            title=f"Check in: {place.name}", subtitle=place.city.name, ref_id=stay.id, links=links, **details,
        ),
        TimelineItem(
            kind="check_out", at=stay.check_out_at, local=stay.check_out_local, timezone=stay.timezone,
            title=f"Check out: {place.name}", subtitle=place.city.name, ref_id=stay.id, links=links, **details,
        ),
    ]


def visit_zone(day: date, stays: list[StayRead], legs: list[LegRead]) -> str | None:
    """The zone a visit's time is read in: the stay covering that day, else the latest arrival up to it."""
    stay = next((s for s in stays if s.check_in_local.date() <= day <= s.check_out_local.date()), None)
    if stay is not None:
        return stay.timezone
    before = [leg for leg in legs if leg.arrives_local.date() <= day]
    return max(before, key=lambda leg: leg.arrives_at).arrives_tz if before else None


# Where an untimed visit sorts: after everything else on its day.
_END_OF_DAY = time(23, 59, 59)


def _visit_item(visit: VisitRead, stays: list[StayRead], legs: list[LegRead], home: ZoneInfo) -> TimelineItem:
    day = visit.visit_date
    zone = visit_zone(day, stays, legs) or home.key
    local = datetime.combine(day, visit.visit_time or _END_OF_DAY)
    return TimelineItem(
        kind="visit", at=to_utc(local, zone), local=local, timezone=zone, title=visit.place.name, subtitle=visit.notes,
        ref_id=visit.id, links={"map": visit.place.maps_link}, city=visit.place.city, status=visit.status,
        grade=visit.grade, timed=visit.visit_time is not None,
    )


def leave_home_at(legs: list[LegRead], leave_minutes: int) -> datetime | None:
    """When to leave home for the trip's first leg, if that leg is a flight (the buffer and the ride to the airport)."""
    first = min(legs, key=lambda leg: (leg.departs_at, leg.id), default=None)
    if first is None or first.mode != "flight":
        return None
    return first.departs_at - timedelta(minutes=leave_minutes)


# Which timeline rows a warning points at: (item kind, which id of the warning identifies it).
_WARNING_ROWS = {
    "long_wait_before_check_in": (("arrival", "leg_id"), ("check_in", "stay_id")),
    "arrives_after_check_out": (("arrival", "leg_id"), ("check_out", "stay_id")),
    "tight_connection": (("leg", "leg_id"),),
    "overlapping_legs": (("leg", "leg_id"),),
    "leg_not_paid": (("leg", "leg_id"),),
    "broken_leg_chain": (("leg", "leg_id"),),
    "stay_not_paid": (("check_in", "stay_id"),),
    "overlapping_stays": (("check_in", "stay_id"),),
    "outside_trip_dates": (("leg", "leg_id"), ("check_in", "stay_id")),
    "no_booking_reference": (("leg", "leg_id"), ("check_in", "stay_id")),
}


def _flag_warnings(items: list[TimelineItem], warnings: list[TripWarning]) -> None:
    for warning in warnings:
        if warning.visit_id is not None:
            for item in items:
                if item.kind == "visit" and item.ref_id == warning.visit_id:
                    item.warnings.append(warning.message)
        for kind, id_field in _WARNING_ROWS.get(warning.kind, ()):
            ref_id = getattr(warning, id_field)
            for item in items:
                if item.kind == kind and item.ref_id == ref_id:
                    item.warnings.append(warning.message)


def build_timeline(
    legs: list[LegRead],
    stays: list[StayRead],
    leave_home: datetime | None = None,
    home_address: str | None = None,
    warnings: list[TripWarning] | None = None,
    home_zone: ZoneInfo | None = None,
    visits: list[VisitRead] | None = None,
) -> list[TimelineItem]:
    """Legs, arrivals, check-ins/outs, leaving home and the dated visits that were not missed, in time order."""
    home = home_zone or local_timezone()
    first_id = min(legs, key=lambda leg: (leg.departs_at, leg.id)).id if legs else None
    items = [_leg_item(leg, stays, home_address, leg.id == first_id) for leg in legs]
    items.extend(_arrival_item(leg, stays) for leg in legs)
    if leave_home is not None:
        first = min(legs, key=lambda leg: (leg.departs_at, leg.id))
        items.append(TimelineItem(
            kind="leave_home", at=leave_home, local=to_local(leave_home, first.departs_tz), timezone=first.departs_tz,
            title="Leave home for the airport", subtitle=f"{first.origin} \u2192 {first.destination}", ref_id=first.id,
            city=first.origin_city,
        ))
    for stay in stays:
        items.extend(_stay_items(stay))
    items.extend(
        _visit_item(visit, stays, legs, home)
        for visit in visits or [] if visit.visit_date is not None and visit.status != "missed"
    )
    _flag_warnings(items, warnings or [])
    _add_home_offsets(items, home)
    return sorted(items, key=lambda item: (item.at, item.ref_id))


def find_warnings(
    legs: list[LegRead],
    stays: list[StayRead],
    tight_connection_min: int = DEFAULT_TIGHT_CONNECTION_MIN,
    long_wait_hours: int = DEFAULT_LONG_WAIT_HOURS,
) -> list[TripWarning]:
    """Only from data that exists: no stay means no check-in warning, no legs means no leg warnings.

    A connection shorter than `tight_connection_min` is tight; arriving more than `long_wait_hours` before the room
    is ready is worth a heads-up (luggage storage, a cafe).
    """
    tight_connection = timedelta(minutes=tight_connection_min)
    long_wait = timedelta(hours=long_wait_hours)
    warnings: list[TripWarning] = []
    ordered = sorted(legs, key=lambda leg: (leg.departs_at, leg.id))

    for prev, nxt in zip(ordered, ordered[1:]):
        if nxt.departs_at < prev.arrives_at:
            warnings.append(TripWarning(
                kind="overlapping_legs", leg_id=nxt.id,
                message=f"{nxt.origin} → {nxt.destination} departs before {prev.origin} → {prev.destination} arrives",
            ))
            continue
        connected = _same_place(prev.destination, nxt.origin) or _same_place(nxt.origin, prev.destination)
        gap = nxt.departs_at - prev.arrives_at
        if connected and gap < tight_connection:
            warnings.append(TripWarning(
                kind="tight_connection", leg_id=nxt.id,
                message=f"Only {_hours(gap)} to connect in {prev.destination}",
            ))

    for stay in stays:
        for leg in ordered:
            if not _end_at_city(leg.destination, leg.destination_city.id if leg.destination_city else None, stay.place):
                continue
            wait = stay.check_in_at - leg.arrives_at
            if timedelta(0) <= wait <= ARRIVAL_WINDOW and wait > long_wait:
                warnings.append(TripWarning(
                    kind="long_wait_before_check_in", leg_id=leg.id, stay_id=stay.id,
                    message=(
                        f"Arrives in {leg.destination} {_hours(wait)} before check-in at {stay.place.name} "
                        f"({to_local(stay.check_in_at, stay.timezone):%H:%M})"
                    ),
                ))
            if leg.departs_at < stay.check_out_at < leg.arrives_at:
                warnings.append(TripWarning(
                    kind="arrives_after_check_out", leg_id=leg.id, stay_id=stay.id,
                    message=f"Arrives in {leg.destination} after check-out from {stay.place.name}",
                ))
    return warnings
