import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo
from typing import Any

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import build_model, optional_int, parse_bool, parse_ids, parse_int, parse_tags, require_int
from app.features.location.cities.schemas import CityFilters
from app.features.location.cities.service import CityService
from app.features.location.countries.service import CountryService
from app.features.travel.constants import TRIP_STATUS_FILTERS
from app.features.travel.errors import TravelConflictError, TravelNotFoundError
from app.features.travel.default_tags import TripDefaultTagService
from app.features.travel.legs.schemas import LegCreate, LegRead, LegUpdate
from app.features.travel.links.schemas import WebLinkCreate, WebLinkRead, WebLinkUpdate
from app.features.travel.links.service import WebLinkService
from app.features.travel.other_events import OtherEvent, TripSnoozeService
from app.features.travel.legs.service import LegService
from app.features.travel.insights.service import TravelInsightsService
from app.features.travel.recap.service import TripRecapService
from app.features.location.errors import LocationConflictError
from app.features.location.places.service import PlaceService
from app.features.travel.ideas.schemas import IdeaCreate, IdeaDetail, IdeaFilters, IdeaRead, IdeaUpdate, PriceCreate
from app.features.travel.ideas.service import IdeaService
from app.features.travel.profile.service import TravelProfileService
from app.features.travel.settings_schemas import TravelSettingsUpdate
from app.features.travel.settings_service import TravelSettingsService
from app.features.travel.places.schemas import TravelPlaceCreate, TravelPlaceRead, TravelPlaceUpdate
from app.features.travel.places.service import TravelPlaceService
from app.features.travel.stays.schemas import StayCreate, StayRead, StayUpdate
from app.features.travel.stays.service import StayService
from app.features.travel.travelers.schemas import TravelerCreate, TravelerRead, TravelerUpdate
from app.features.travel.travelers.service import TravelerService
from app.features.travel.transaction_links.schemas import ApplyTripTagsItem
from app.features.travel.transaction_links.service import TransactionLinkService, TransferNotLinkableError
from app.features.travel.trips.forecast_service import TripForecastService
from app.features.travel.trips.schemas import TripCreate, TripFilters, TripRead, TripUpdate
from app.features.travel.trips.service import TripService
from app.features.travel.visits.schemas import VisitCreate, VisitFilters, VisitRead, VisitUpdate
from app.features.travel.visits.note_log import append_note, pick_note_visit
from app.features.travel.visits.service import VisitService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TravelServices:
    trips: TripService
    legs: LegService
    stays: StayService
    travelers: TravelerService
    places: TravelPlaceService
    visits: VisitService
    links: TransactionLinkService
    default_tags: TripDefaultTagService
    recap: TripRecapService
    forecast: TripForecastService
    insights: TravelInsightsService | None = None
    web_links: WebLinkService | None = None
    cities: CityService | None = None
    countries: CountryService | None = None
    # What a place is (finding it by name): location's service.
    base_places: PlaceService | None = None
    # Calendar events during a trip that are not part of it.
    snooze: TripSnoozeService | None = None
    # The travel profile and the settings it is stored in.
    profile: TravelProfileService | None = None
    settings: TravelSettingsService | None = None
    ideas: IdeaService | None = None


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _not_found(what: str, ref: Any) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} {ref} not found")


def _text(arguments: dict[str, Any], key: str) -> str | None:
    value = arguments.get(key)
    return None if value is None else str(value).strip() or None


def _present(arguments: dict[str, Any], keys: tuple[str, ...]) -> dict[str, str | None]:
    """The given keys that were passed; an empty value is kept as None, which clears the field on update."""
    return {k: _text(arguments, k) for k in keys if k in arguments}


def _flag(arguments: dict[str, Any], key: str) -> bool:
    return str(arguments.get(key, "")).strip().lower() in ("1", "true", "yes", "on")


def _date(value: str | None, name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _bad_request(f"{name} must be a date as YYYY-MM-DD, got {value!r}")


def _time(value: str | None, name: str) -> time | None:
    if not value:
        return None
    try:
        return time.fromisoformat(value)
    except ValueError:
        raise _bad_request(f"{name} must be a time as HH:MM, got {value!r}")


# "my next trip" has no name to search for: it means the soonest upcoming or ongoing trip.
_NEXT_WORDS = ("next", "upcoming", "current")


def _is_id(ref: str) -> bool:
    return ref.isdigit()


# ---- resolving references --------------------------------------------------

async def _find_trip(services: TravelServices, ref: str) -> TripRead:
    """A trip by id, or by name: the soonest current trip whose name contains the text, else the latest past one."""
    if _is_id(ref):
        trip = await services.trips.get_trip(int(ref))
        if trip is None:
            raise _not_found("Trip", ref)
        return trip
    if ref.lower() in _NEXT_WORDS:
        found = await services.trips.get_trips(TripFilters(status="current", tag=None, q=None, date_from=None, date_to=None, limit=1, offset=0))
        if found:
            return found[0]
        raise _not_found("Trip", "(no upcoming trip)")
    for scope in ("current", "past"):
        found = await services.trips.get_trips(TripFilters(status=scope, tag=None, q=ref, date_from=None, date_to=None, limit=5, offset=0))
        if found:
            return found[0]
    raise _not_found("Trip", repr(ref))


async def _find_place(
    services: TravelServices, ref: str, kind: str | None = None, city: str | None = None, country: str | None = None,
    create: bool = False,
) -> TravelPlaceRead:
    """A place by id or name, by the rule every command uses: everyday places and the home city first, else the
    places in `city`; a 409 when the name is in several cities. Created when `create` and none matches, in `city`
    and `country` (both, or neither for the home city)."""
    if not _is_id(ref):
        match = None
        if not city:
            match = await services.base_places.find(ref)
        elif (city_id := await _existing_city_id(services, city, country)) is not None:
            match = await services.base_places.find(ref, city_id)
        if match is not None:
            ref = str(match.id)
    if _is_id(ref):
        place = await services.places.get_place(int(ref))
        if place is None:
            raise _not_found("Place", ref)
        return place
    if not create:
        raise _not_found("Place", repr(ref))
    if bool(city) != bool(country):
        raise _bad_request(f"Which city and country is {ref} in? Give both, or neither for the home city")
    where = {"city": city, "country": country} if city else {"city_id": await services.base_places.default_city_id()}
    return await services.places.create_place(build_model(TravelPlaceCreate, kind=kind or "other", name=ref, **where))


async def _existing_city_id(services: TravelServices, city: str, country: str | None) -> int | None:
    """The one city of that name (in `country` when given), or None when there is none or several."""
    found = await services.cities.get_cities(CityFilters(country_id=None, q=city))
    matches = [c for c in found if c.name.lower() == city.lower() and (not country or c.country.name.lower() == country.lower())]
    return matches[0].id if len(matches) == 1 else None


# ---- summaries ---------------------------------------------------------------

def _trip_summary(trip: TripRead) -> dict[str, Any]:
    return {
        "id": trip.id, "name": trip.name, "start_date": trip.start_date.isoformat(), "end_date": trip.end_date.isoformat(),
        "status": trip.status, "travelers": trip.travelers, "tags": trip.tags,
        "photo_album_url": trip.photo_album_url,
    }


def _traveler_summary(person: TravelerRead) -> dict[str, Any]:
    return {
        "id": person.id, "label": person.label, "age_on_trip": person.age_on_trip, "age": person.age,
        "birth_year": person.birth_year, "needs": person.needs,
    }


def _leg_summary(leg: LegRead) -> dict[str, Any]:
    return {
        "id": leg.id, "mode": leg.mode, "from": leg.origin, "to": leg.destination,
        "departs": leg.departs_local.isoformat(timespec="minutes"), "departs_tz": leg.departs_tz,
        "arrives": leg.arrives_local.isoformat(timespec="minutes"), "arrives_tz": leg.arrives_tz,
        "carrier": leg.carrier, "number": leg.number, "booking_ref": leg.booking_ref, "seat": leg.seat, "notes": leg.notes,
    }


def _stay_summary(stay: StayRead) -> dict[str, Any]:
    return {
        "id": stay.id, "place_id": stay.place_id, "place": stay.place.name, "city": stay.place.city.name,
        "check_in": stay.check_in_local.isoformat(timespec="minutes"), "check_out": stay.check_out_local.isoformat(timespec="minutes"),
        "timezone": stay.timezone, "booking_ref": stay.booking_ref, "grade": stay.grade, "notes": stay.notes,
    }


def _visit_summary(visit: VisitRead) -> dict[str, Any]:
    return {
        "id": visit.id, "place_id": visit.place_id, "place": visit.place.name, "city": visit.place.city.name,
        "trip_id": visit.trip_id, "status": visit.status,
        "date": visit.visit_date.isoformat() if visit.visit_date else None,
        "time": visit.visit_time.isoformat(timespec="minutes") if visit.visit_time else None,
        "grade": visit.grade, "notes": visit.notes,
    }


# ---- links -------------------------------------------------------------------

_OWNERS = ("trip", "place", "city", "country", "idea")


def _link_summary(link: WebLinkRead) -> dict[str, Any]:
    return {"id": link.id, "url": link.url, "title": link.title, "kind": link.kind, "notes": link.notes}


async def _find_city(services: TravelServices, ref: str, country: str | None) -> int:
    """A city by id, or by exact name (case-insensitive); a name found in several countries is refused, never guessed."""
    if _is_id(ref):
        return int(ref)
    found = await services.cities.get_cities(CityFilters(country_id=None, q=ref))
    matches = [c for c in found if c.name.lower() == ref.lower()]
    if country:
        matches = [c for c in matches if c.country.name.lower() == country.lower()]
    if not matches:
        raise _not_found("City", repr(ref))
    if len(matches) > 1:
        countries = ", ".join(c.country.name for c in matches)
        raise _bad_request(f"{ref} exists in several countries ({countries}): add the country")
    return matches[0].id


async def _find_country(services: TravelServices, ref: str) -> int:
    if _is_id(ref):
        return int(ref)
    matches = [c for c in await services.countries.get_countries() if c.name.lower() == ref.lower()]
    if not matches:
        raise _not_found("Country", repr(ref))
    return matches[0].id


async def _link_owner(arguments: dict[str, Any], services: TravelServices) -> tuple[str, int]:
    """The one owner (trip, place, city or country) a link command is about, by id or name."""
    given = [(kind, _text(arguments, kind)) for kind in _OWNERS if _text(arguments, kind)]
    # A country given next to a city only narrows the city.
    if len(given) == 2 and {k for k, _ in given} == {"city", "country"}:
        given = [g for g in given if g[0] == "city"]
    if len(given) != 1:
        raise _bad_request("Give exactly one of trip, place, city, country or idea (an id or a name; an idea is an id)")
    kind, ref = given[0]
    if kind == "trip":
        return kind, (await _find_trip(services, ref)).id
    if kind == "place":
        return kind, (await _find_place(services, ref)).id
    if kind == "city":
        return kind, await _find_city(services, ref, _text(arguments, "country"))
    if kind == "idea":
        if not _is_id(ref):
            raise _bad_request("idea is an id")
        return kind, int(ref)
    return kind, await _find_country(services, ref)


async def _web_link(command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    if command == "suggest":
        ref = _text(arguments, "trip")
        if not ref:
            raise _bad_request("trip is required")
        trip = await _find_trip(services, ref)
        detail = await services.trips.get_trip_detail(trip.id)
        cities = [c.city for c in detail.cities if c.role in ("home", "stayed")]
        countries = {c.country.id: c.country for c in cities}
        return {
            "trip": trip.name,
            "cities": [{"id": c.id, "name": c.name, "country": c.country.name,
                        "saved": [link.url for link in await services.web_links.get_city_links(c.id)]} for c in cities],
            "countries": [{"id": c.id, "name": c.name,
                           "saved": [link.url for link in await services.web_links.get_country_links(c.id)]} for c in countries.values()],
        }

    if command == "list":
        kind, owner_id = await _link_owner(arguments, services)
        links = await getattr(services.web_links, f"get_{kind}_links")(owner_id)
        return {"count": len(links), "links": [_link_summary(link) for link in links]}

    if command == "add":
        url = _text(arguments, "url")
        kind, owner_id = await _link_owner(arguments, services)
        data = build_model(WebLinkCreate, url=url, kind=_text(arguments, "kind"), title=_text(arguments, "title"), notes=_text(arguments, "notes"))
        link = await getattr(services.web_links, f"create_{kind}_link")(owner_id, data)
        return {"id": link.id, "message": f"Link saved on {kind} {owner_id}", **_link_summary(link)}

    if command == "update":
        link_id = require_int(arguments, "id")
        fields = _present(arguments, ("url", "kind", "title", "notes"))
        if not fields:
            raise _bad_request("Nothing to update")
        link = await services.web_links.update_link(link_id, build_model(WebLinkUpdate, **fields))
        if link is None:
            raise _not_found("Link", link_id)
        return {"id": link.id, "message": f"Link {link.id} updated", **_link_summary(link)}

    if command == "delete":
        link_id = require_int(arguments, "id")
        if not await services.web_links.delete_link(link_id):
            raise _not_found("Link", link_id)
        return {"message": f"Link {link_id} deleted"}

    raise _bad_request(f"Unknown link command: {command}")


# ---- dispatch ------------------------------------------------------------------

async def handle_travel(cmd_type: str, command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    logger.debug("handle_travel: %s.%s args_keys=%s", cmd_type, command, list(arguments.keys()))
    handlers = {
        "travel_trip": _trip, "travel_leg": _leg, "travel_stay": _stay, "travel_traveler": _traveler, "travel_visit": _visit,
        "travel_link": _web_link, "travel_profile": _profile, "travel_idea": _idea,
    }
    handler = handlers.get(cmd_type)
    if handler is None:
        raise _bad_request(f"Unknown travel command group: {cmd_type}")
    try:
        return await handler(command, arguments, services)
    except TravelNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except (TravelConflictError, LocationConflictError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc) or "Conflict")
    except (TransferNotLinkableError, ValueError) as exc:
        raise _bad_request(str(exc))


async def _link(kind: str, arguments: dict[str, Any], services: TravelServices, unlink: bool) -> Any:
    entity_id, transaction_id = require_int(arguments, "id"), require_int(arguments, "transaction_id")
    if unlink:
        if not await services.links.unlink(kind, entity_id, transaction_id):
            raise _bad_request("That transaction is not linked")
        return {"message": f"Transaction {transaction_id} unlinked from {kind[:-1]} {entity_id}"}
    linked = await services.links.link(kind, entity_id, transaction_id)
    return {"message": f"Transaction {transaction_id} linked to {kind[:-1]} {entity_id}", "cost": linked.cost.model_dump(mode="json")}


def _other_events_summary(events: list[OtherEvent]) -> dict[str, list[dict[str, Any]]]:
    """Recurring events grouped per event with the dates to skip; one-off events listed as they are."""
    recurring: dict[int, dict[str, Any]] = {}
    one_off: list[dict[str, Any]] = []
    for event in sorted(events, key=lambda e: e.start_datetime):
        if not event.recurring:
            one_off.append({
                "event_id": event.event_id, "title": event.title,
                "start": event.start_datetime.isoformat(), "all_day": event.all_day,
            })
            continue
        entry = recurring.setdefault(event.event_id, {
            "event_id": event.event_id, "title": event.title,
            "time": None if event.all_day else event.start_datetime.strftime("%H:%M"), "dates": [],
        })
        entry["dates"].append(event.start_datetime.date().isoformat())
    return {"recurring": list(recurring.values()), "one_off": one_off}


async def _trip(command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    if command == "list":
        status_filter = _text(arguments, "status") or "current"
        limit = optional_int(arguments, "limit", 20)
        tags = parse_tags(arguments.get("tag"))
        if status_filter not in TRIP_STATUS_FILTERS:
            raise _bad_request(f"status must be one of {', '.join(TRIP_STATUS_FILTERS)}, got {status_filter!r}")
        filters = TripFilters(
            status=status_filter, tag=tags or None, q=_text(arguments, "q"), date_from=None, date_to=None,
            city=_text(arguments, "city"), country=_text(arguments, "country"), limit=limit, offset=0,
        )
        trips = await services.trips.get_trips(filters)
        return {"count": len(trips), "trips": [_trip_summary(t) for t in trips]}

    if command == "get":
        ref = _text(arguments, "trip")
        if not ref:
            raise _bad_request("trip is required")
        trip = await _find_trip(services, ref)
        detail = await services.trips.get_trip_detail(trip.id, include_all_visits=_flag(arguments, "all_visits"))
        costs = await services.links.get_trip_costs(trip.id)
        return {
            **_trip_summary(detail),
            "preferences": detail.preferences, "notes": detail.notes, "finance_tags": detail.default_tag_names,
            "checklist_note_id": detail.checklist_note_id,
            "legs": [_leg_summary(leg) for leg in detail.legs],
            "stays": [_stay_summary(s) for s in detail.stays],
            "people": [_traveler_summary(p) for p in detail.people],
            "visits": [_visit_summary(v) for v in detail.visits],
            "hidden_visits": detail.hidden_visit_count,
            "leave_home_at": detail.leave_home_at.isoformat() if detail.leave_home_at else None,
            "warnings": [w.message for w in detail.warnings],
            "cost": costs.total.model_dump(mode="json") if costs else None,
        }

    if command == "add":
        name = _text(arguments, "name")
        data = build_model(
            TripCreate,
            name=name, start_date=_date(_text(arguments, "start"), "start"), end_date=_date(_text(arguments, "end"), "end"),
            travelers=_text(arguments, "travelers"), preferences=_text(arguments, "preferences"),
            notes=_text(arguments, "notes"), default_tag_names=_text(arguments, "finance_tags"),
            checklist_note_id=parse_int(arguments.get("checklist_note"), "checklist_note"), tags=parse_tags(arguments.get("tags")),
            photo_album_url=_text(arguments, "album"),
        )
        trip = await services.trips.create_trip(data)
        return {"id": trip.id, "message": f"Trip '{trip.name}' created for {trip.start_date} to {trip.end_date}"}

    if command == "update":
        trip_id = require_int(arguments, "id")
        fields = _present(arguments, ("name", "travelers", "preferences", "notes"))
        if "start" in arguments:
            fields["start_date"] = _date(_text(arguments, "start"), "start")
        if "end" in arguments:
            fields["end_date"] = _date(_text(arguments, "end"), "end")
        if "finance_tags" in arguments:
            fields["default_tag_names"] = _text(arguments, "finance_tags")
        if "checklist_note" in arguments:
            fields["checklist_note_id"] = parse_int(arguments.get("checklist_note"), "checklist_note")
        if "tags" in arguments:
            fields["tags"] = parse_tags(arguments.get("tags"))
        if "album" in arguments:
            fields["photo_album_url"] = _text(arguments, "album") or ""
        if not fields:
            raise _bad_request("Nothing to update")
        trip = await services.trips.update_trip(trip_id, build_model(TripUpdate, **fields))
        if trip is None:
            raise _not_found("Trip", trip_id)
        return {"id": trip.id, "message": f"Trip '{trip.name}' updated"}

    if command == "delete":
        trip_id = require_int(arguments, "id")
        if not await services.trips.delete_trip(trip_id):
            raise _not_found("Trip", trip_id)
        return {"message": f"Trip {trip_id} deleted"}

    if command == "costs":
        trip_id = require_int(arguments, "id")
        costs = await services.links.get_trip_costs(trip_id)
        if costs is None:
            raise _not_found("Trip", trip_id)
        return costs.model_dump(mode="json")

    if command == "recap":
        ref = _text(arguments, "trip")
        if not ref:
            raise _bad_request("trip is required")
        trip = await _find_trip(services, ref)
        recap = await services.recap.get_recap(trip.id)
        if recap is None:
            raise _not_found("Trip", trip.id)
        return recap.model_dump(mode="json")

    if command == "forecast":
        ref = _text(arguments, "trip")
        if not ref:
            raise _bad_request("trip is required")
        trip = await _find_trip(services, ref)
        forecast = await services.forecast.get_forecast(trip.id)
        if forecast is None:
            raise _not_found("Trip", trip.id)
        return forecast.model_dump(mode="json")

    if command == "today":
        ref = _text(arguments, "trip")
        if ref:
            trip = await _find_trip(services, ref)
        else:
            ongoing = await services.trips.get_trips(
                TripFilters(status="ongoing", tag=None, q=None, date_from=None, date_to=None, limit=1, offset=0)
            )
            if not ongoing:
                raise _not_found("Trip", "(no ongoing trip)")
            trip = ongoing[0]
        today = await services.trips.get_today(trip.id)
        if today is None:
            raise _not_found("Trip", trip.id)
        return today.model_dump(mode="json")

    if command == "other_events":
        ref = _text(arguments, "trip")
        if not ref:
            raise _bad_request("trip is required")
        if services.snooze is None:
            raise _bad_request("Other events are not available here")
        trip = await _find_trip(services, ref)
        events = await services.snooze.get_other_events(trip.id)
        if events is None:
            raise _not_found("Trip", trip.id)
        return {"trip_id": trip.id, "trip_name": trip.name, **_other_events_summary(events)}

    if command == "insights":
        if services.insights is None:
            raise _bad_request("Travel insights are not available here")
        insights = await services.insights.get_insights(
            include_upcoming=_flag(arguments, "include_upcoming"), tags=parse_tags(arguments.get("tag")) or None,
        )
        return insights.model_dump(mode="json")

    if command == "apply_tags":
        trip_id = require_int(arguments, "id")
        ids = parse_ids(arguments.get("ids"))
        before, after = optional_int(arguments, "before", 0), optional_int(arguments, "after", 0)
        try:
            result = await services.default_tags.apply(
                trip_id, [ApplyTripTagsItem(transaction_id=i) for i in ids], before, after,
            )
        except TravelNotFoundError:
            raise _not_found("Trip", trip_id)
        except ValueError as exc:
            raise _bad_request(str(exc))
        return {
            "message": f"{result.tagged} expense(s) tagged with the trip's tags and their place ({result.added} tag(s) "
                       "added); a place that is not certain is trip-review",
            "tags": result.tags, "added": result.added, "tagged": result.tagged,
        }

    raise _bad_request(f"Unknown trip command: {command}")


_PROFILE_FIELDS = {
    "people": "profile_people", "airports": "profile_airports", "max_hours_kids": "profile_max_flight_hours_kids",
    "max_hours_adults": "profile_max_flight_hours_adults", "direct_only": "profile_direct_only",
    "likes": "profile_likes", "dislikes": "profile_dislikes", "notes": "profile_notes",
}


async def _profile(command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    if command == "get":
        return (await services.profile.get()).model_dump(mode="json")

    if command == "pto":
        start, end = _text(arguments, "start"), _text(arguments, "end")
        if not start or not end:
            raise _bad_request("start and end (YYYY-MM-DD) are required")
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if last < first:
            raise _bad_request("end must not be before start")
        return (await services.profile.pto_needed(first, last)).model_dump(mode="json")

    if command == "set":
        fields: dict[str, Any] = {}
        for key, field in _PROFILE_FIELDS.items():
            if key not in arguments:
                continue
            if key == "direct_only":
                fields[field] = parse_bool(arguments[key], key)
            elif key.startswith("max_hours"):
                fields[field] = parse_int(arguments[key], key) or 0
            else:
                # An empty value clears a text field; "\n" in a one-line value separates the lines.
                fields[field] = (_text(arguments, key) or "").replace("\\n", "\n")
        if not fields:
            raise _bad_request("Nothing to set: pass at least one of --" + ", --".join(k.replace("_", "-") for k in _PROFILE_FIELDS))
        await services.settings.update(build_model(TravelSettingsUpdate, **fields))
        return {"message": "Travel profile updated: " + ", ".join(sorted(fields)), "profile": (await services.profile.get()).model_dump(mode="json")}

    raise _bad_request(f"Unknown profile command: {command}")


_IDEA_TEXT = ("region", "season", "strategy", "travelers", "estimate_breakdown", "notes", "source", "airports", "likes", "dislikes", "profile_notes", "dropped_reason")
_IDEA_MONEY = ("target_price", "budget", "estimate")
_IDEA_RENAMED = {"target_price": "target_price_eur", "budget": "budget_eur", "estimate": "estimated_cost_eur"}


def _idea_summary(idea: IdeaRead) -> dict[str, Any]:
    # JSON mode: the command result is stored in a JSON column, which takes no Decimal or date.
    data = idea.model_dump(mode="json")
    latest = (data["figures"] or {}).get("latest")
    when = f"{data['window_start']} to {data['window_end']}" if idea.window_start else " ".join(str(x) for x in (idea.season, idea.year) if x) or None
    return {
        "id": idea.id, "title": idea.title, "status": idea.status, "strategy": idea.strategy, "when": when,
        "cities": [f"{c.name} ({c.country.name})" for c in idea.cities], "region": idea.region,
        "budget_eur": data["budget_eur"], "estimated_cost_eur": data["estimated_cost_eur"], "estimated_on": data["estimated_on"],
        "target_price_eur": data["target_price_eur"], "target_discount_pct": idea.target_discount_pct,
        "latest_price_eur": latest["total_eur"] if latest else None,
        "target_met": idea.figures.target_met if idea.figures else None, "trip_id": idea.trip_id, "tags": idea.tags,
    }


def _idea_fields(arguments: dict[str, Any]) -> dict[str, Any]:
    """The idea fields passed as arguments; an empty value is kept as None, which clears it on update."""
    fields: dict[str, Any] = _present(arguments, _IDEA_TEXT)
    for key in _IDEA_MONEY:
        if key in arguments:
            fields[_IDEA_RENAMED[key]] = _text(arguments, key)
    for key in ("nights_min", "nights_max", "year", "max_flight_hours", "target_discount_pct"):
        if key in arguments:
            fields[key] = parse_int(arguments[key], key)
    if "direct_only" in arguments:
        fields["direct_only"] = None if _text(arguments, "direct_only") is None else parse_bool(arguments["direct_only"], "direct_only")
    for key, field in (("from", "window_start"), ("to", "window_end"), ("estimated_on", "estimated_on")):
        if key in arguments:
            text = _text(arguments, key)
            fields[field] = date.fromisoformat(text) if text else None
    return fields


async def _idea_city_ids(arguments: dict[str, Any], services: TravelServices) -> list[int] | None:
    if "cities" not in arguments:
        return None
    return [await _find_city(services, ref.strip(), None) for ref in (_text(arguments, "cities") or "").split(",") if ref.strip()]


async def _idea(command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    if command == "list":
        filters = IdeaFilters(
            status=_text(arguments, "status") or "active", strategy=_text(arguments, "strategy"), season=_text(arguments, "season"),
            year=parse_int(arguments.get("year"), "year") if "year" in arguments else None,
            city=await _find_city(services, _text(arguments, "city"), None) if _text(arguments, "city") else None,
            tag=parse_tags(_text(arguments, "tag")) or None,
            target_met=parse_bool(arguments["target_met"], "target_met") if "target_met" in arguments else None,
            limit=optional_int(arguments, "limit", 50), offset=0,
        )
        ideas = await services.ideas.get_ideas(filters)
        return {"count": len(ideas), "ideas": [_idea_summary(i) for i in ideas]}

    if command == "get":
        idea = await services.ideas.get_idea(require_int(arguments, "id"))
        if idea is None:
            raise _not_found("Idea", arguments.get("id"))
        return idea.model_dump(mode="json")

    if command == "add":
        title = _text(arguments, "title")
        fields = _idea_fields(arguments)
        fields = {k: v for k, v in fields.items() if v is not None}
        city_ids = await _idea_city_ids(arguments, services) or []
        data = build_model(IdeaCreate, title=title, city_ids=city_ids, tags=parse_tags(_text(arguments, "tags")), **fields)
        idea = await services.ideas.create_idea(data)
        return {"id": idea.id, "message": f"Idea {idea.id} added: {idea.title}"}

    if command == "update":
        idea_id = require_int(arguments, "id")
        fields = _idea_fields(arguments)
        if "title" in arguments:
            fields["title"] = _text(arguments, "title")
        if "status" in arguments:
            fields["status"] = _text(arguments, "status")
        city_ids = await _idea_city_ids(arguments, services)
        if city_ids is not None:
            fields["city_ids"] = city_ids
        if "tags" in arguments:
            fields["tags"] = parse_tags(_text(arguments, "tags"))
        if not fields:
            raise _bad_request("Nothing to update")
        idea = await services.ideas.update_idea(idea_id, build_model(IdeaUpdate, **fields))
        if idea is None:
            raise _not_found("Idea", idea_id)
        return {"id": idea.id, "message": f"Idea {idea.id} updated"}

    if command in ("shortlist", "drop"):
        idea_id = require_int(arguments, "id")
        fields: dict[str, Any] = {"status": "shortlisted" if command == "shortlist" else "dropped"}
        if command == "drop":
            fields["dropped_reason"] = _text(arguments, "reason")
        idea = await services.ideas.update_idea(idea_id, build_model(IdeaUpdate, **fields))
        if idea is None:
            raise _not_found("Idea", idea_id)
        return {"id": idea.id, "message": f"Idea {idea.id} {idea.status}"}

    if command == "book":
        idea_id = require_int(arguments, "id")
        trip = await _find_trip(services, _text(arguments, "trip") or "")
        idea = await services.ideas.book_idea(idea_id, trip.id)
        if idea is None:
            raise _not_found("Idea", idea_id)
        return {"id": idea.id, "message": f"Idea {idea.id} booked as trip {trip.id}"}

    if command == "delete":
        idea_id = require_int(arguments, "id")
        if not await services.ideas.delete_idea(idea_id):
            raise _not_found("Idea", idea_id)
        return {"message": f"Idea {idea_id} deleted"}

    if command == "price":
        idea_id = require_int(arguments, "id")
        fields = {}
        for key, field in (("flights", "flights_eur"), ("stay", "stay_eur"), ("other", "other_eur")):
            if key in arguments and _text(arguments, key) is not None:
                fields[field] = _text(arguments, key)
        for key, field in (("depart", "depart_date"), ("return", "return_date"), ("date", "observed_on")):
            if _text(arguments, key):
                fields[field] = date.fromisoformat(_text(arguments, key))
        for key in ("source", "url", "note"):
            if _text(arguments, key):
                fields[key] = _text(arguments, key)
        if _text(arguments, "city"):
            fields["city_id"] = await _find_city(services, _text(arguments, "city"), None)
        price = await services.ideas.add_price(idea_id, build_model(PriceCreate, **fields))
        return {"id": price.id, "message": f"Price {price.total_eur} EUR logged on idea {idea_id}", "total_eur": str(price.total_eur)}

    if command == "prices":
        found = await services.ideas.get_prices(require_int(arguments, "id"))
        if found is None:
            raise _not_found("Idea", arguments.get("id"))
        return {"prices": [p.model_dump(mode="json") for p in found[0]], "figures": found[1].model_dump(mode="json")}

    raise _bad_request(f"Unknown idea command: {command}")


async def _traveler(command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    fields: dict[str, Any] = {}
    for key in ("age", "birth_year"):
        if key in arguments:
            fields[key] = parse_int(arguments[key], key)
    if "needs" in arguments:
        fields["needs"] = [n.strip().lower() for n in (_text(arguments, "needs") or "").split(",") if n.strip()]

    if command == "list":
        ref = _text(arguments, "trip")
        if not ref:
            raise _bad_request("trip is required")
        trip = await _find_trip(services, ref)
        people = await services.travelers.get_travelers(trip.id)
        return {"trip_id": trip.id, "count": len(people), "travelers": [_traveler_summary(p) for p in people]}

    if command == "add":
        ref = _text(arguments, "trip")
        if not ref:
            raise _bad_request("trip is required")
        trip = await _find_trip(services, ref)
        data = build_model(TravelerCreate, trip_id=trip.id, label=_text(arguments, "label"), **fields)
        person = await services.travelers.create_traveler(data)
        return {"id": person.id, "message": f"Traveller {person.label} added to trip {trip.id}"}

    if command == "update":
        person_id = require_int(arguments, "id")
        if "label" in arguments:
            fields["label"] = _text(arguments, "label")
        if not fields:
            raise _bad_request("Nothing to update")
        person = await services.travelers.update_traveler(person_id, build_model(TravelerUpdate, **fields))
        if person is None:
            raise _not_found("Traveller", person_id)
        return {"id": person.id, "message": f"Traveller {person.id} updated"}

    if command == "delete":
        person_id = require_int(arguments, "id")
        if not await services.travelers.delete_traveler(person_id):
            raise _not_found("Traveller", person_id)
        return {"message": f"Traveller {person_id} deleted"}

    raise _bad_request(f"Unknown traveller command: {command}")


async def _leg(command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    if command in ("link", "unlink"):
        return await _link("legs", arguments, services, unlink=command == "unlink")

    fields = _present(arguments, (
        "origin", "destination", "origin_code", "destination_code", "carrier", "number", "booking_ref", "booking_url",
        "seat", "notes", "departs_tz", "arrives_tz",
    ))
    if "departs" in arguments:
        fields["departs_at"] = _text(arguments, "departs")
    if "arrives" in arguments:
        fields["arrives_at"] = _text(arguments, "arrives")

    if command == "add":
        trip_id = require_int(arguments, "trip_id")
        data = build_model(LegCreate, trip_id=trip_id, mode=_text(arguments, "mode"), **fields)
        leg = await services.legs.create_leg(data)
        return {"id": leg.id, "message": f"Leg {leg.origin} to {leg.destination} added to trip {trip_id}"}

    if command == "update":
        leg_id = require_int(arguments, "id")
        if "mode" in arguments:
            fields["mode"] = _text(arguments, "mode")
        if not fields:
            raise _bad_request("Nothing to update")
        leg = await services.legs.update_leg(leg_id, build_model(LegUpdate, **fields))
        if leg is None:
            raise _not_found("Leg", leg_id)
        return {"id": leg.id, "message": f"Leg {leg.id} updated"}

    if command == "delete":
        leg_id = require_int(arguments, "id")
        if not await services.legs.delete_leg(leg_id):
            raise _not_found("Leg", leg_id)
        return {"message": f"Leg {leg_id} deleted"}

    raise _bad_request(f"Unknown leg command: {command}")


async def _stay(command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    if command in ("link", "unlink"):
        return await _link("stays", arguments, services, unlink=command == "unlink")

    fields = _present(arguments, ("booking_ref", "booking_url", "notes"))
    if "check_in" in arguments:
        fields["check_in_at"] = _text(arguments, "check_in")
    if "check_out" in arguments:
        fields["check_out_at"] = _text(arguments, "check_out")
    if "tz" in arguments:
        fields["timezone"] = _text(arguments, "tz")
    if "grade" in arguments:
        fields["grade"] = parse_int(arguments.get("grade"), "grade")
    if "trip" in arguments:
        fields["trip_id"] = parse_int(arguments.get("trip"), "trip")

    place_ref, hotel = _text(arguments, "place"), _text(arguments, "hotel")
    if place_ref or hotel:
        place = await _find_place(
            services, place_ref or hotel, kind="hotel", city=_text(arguments, "city"), country=_text(arguments, "country"),
            create=bool(hotel and not place_ref),
        )
        fields["place_id"] = place.id
        if hotel and _text(arguments, "maps_url") and not place.maps_url:
            await services.places.update_place(place.id, TravelPlaceUpdate(maps_url=_text(arguments, "maps_url")))

    if command == "add":
        if "trip_id" not in fields and _text(arguments, "trip_id"):
            fields["trip_id"] = require_int(arguments, "trip_id")
        stay = await services.stays.create_stay(build_model(StayCreate, **fields))
        return {"id": stay.id, "message": f"Stay at {stay.place.name} added"}

    if command == "update":
        stay_id = require_int(arguments, "id")
        if not fields:
            raise _bad_request("Nothing to update")
        stay = await services.stays.update_stay(stay_id, build_model(StayUpdate, **fields))
        if stay is None:
            raise _not_found("Stay", stay_id)
        return {"id": stay.id, "message": f"Stay {stay.id} updated"}

    if command == "delete":
        stay_id = require_int(arguments, "id")
        if not await services.stays.delete_stay(stay_id):
            raise _not_found("Stay", stay_id)
        return {"message": f"Stay {stay_id} deleted"}

    raise _bad_request(f"Unknown stay command: {command}")


def _visit_changes(arguments: dict[str, Any]) -> dict[str, Any]:
    changes: dict[str, Any] = _present(arguments, ("notes", "status"))
    if "date" in arguments:
        changes["visit_date"] = _date(_text(arguments, "date"), "date")
    if "time" in arguments:
        changes["visit_time"] = _time(_text(arguments, "time"), "time")
    if "grade" in arguments:
        changes["grade"] = parse_int(arguments.get("grade"), "grade")
    if "trip" in arguments:
        changes["trip_id"] = parse_int(arguments.get("trip"), "trip")
    return changes


async def _visit(command: str, arguments: dict[str, Any], services: TravelServices) -> Any:
    if command in ("link", "unlink"):
        return await _link("visits", arguments, services, unlink=command == "unlink")

    if command == "add":
        ref = _text(arguments, "place")
        if not ref:
            raise _bad_request("place is required")
        place = await _find_place(
            services, ref, kind=_text(arguments, "kind"), city=_text(arguments, "city"),
            country=_text(arguments, "country"), create=True,
        )
        changes = {k: v for k, v in _visit_changes(arguments).items() if v is not None}
        visit = await services.visits.create_visit(build_model(VisitCreate, place_id=place.id, **changes))
        return {"id": visit.id, "message": f"Visit to {place.name} added ({visit.status})"}

    if command == "list":
        trip_ref = _text(arguments, "trip")
        place_ref = _text(arguments, "place")
        filters = VisitFilters(
            trip_id=(await _find_trip(services, trip_ref)).id if trip_ref else None,
            place_id=(await _find_place(services, place_ref)).id if place_ref else None,
            status=_text(arguments, "status"), date_from=_date(_text(arguments, "date_from"), "from"),
            date_to=_date(_text(arguments, "date_to"), "to"), no_trip=_flag(arguments, "no_trip"),
            limit=optional_int(arguments, "limit", 30), offset=optional_int(arguments, "offset", 0),
        )
        visits = await services.visits.get_visits(filters)
        return {"count": len(visits), "visits": [_visit_summary(v) for v in visits]}

    if command == "note":
        text = _text(arguments, "text")
        if not text:
            raise _bad_request("text is required")
        ongoing = await services.trips.get_trips(
            TripFilters(status="ongoing", tag=None, q=None, date_from=None, date_to=None, limit=1, offset=0)
        )
        if not ongoing:
            raise _not_found("Trip", "(no ongoing trip)")
        today = await services.trips.get_today(ongoing[0].id)
        detail = await services.trips.get_trip_detail(ongoing[0].id, include_all_visits=True)
        if today is None or detail is None:
            raise _not_found("Trip", ongoing[0].id)
        local_now = datetime.now(timezone.utc).astimezone(ZoneInfo(today.timezone)).replace(tzinfo=None)
        target = pick_note_visit(detail.visits, local_now)
        if target is None:
            return {"message": "No visit has started yet, so the note was not saved. Use update to edit a specific visit."}
        await services.visits.update_visit(target.id, VisitUpdate(notes=append_note(target.notes, local_now, text)))
        return {"id": target.id, "message": f"Note added to the visit to {target.place.name}"}

    if command == "update":
        visit_id = require_int(arguments, "id")
        changes = _visit_changes(arguments)
        if "place" in arguments:
            ref = _text(arguments, "place")
            if not ref:
                raise _bad_request("place cannot be empty")
            changes["place_id"] = (await _find_place(services, ref)).id
        if not changes:
            raise _bad_request("Nothing to update")
        visit = await services.visits.update_visit(visit_id, build_model(VisitUpdate, **changes))
        if visit is None:
            raise _not_found("Visit", visit_id)
        return {"id": visit.id, "message": f"Visit {visit.id} updated"}

    if command in ("visited", "missed"):
        visit_id = require_int(arguments, "id")
        changes = {"status": command}
        if command == "visited":
            changes.update({k: v for k, v in _visit_changes(arguments).items() if k in ("grade", "notes", "visit_date")})
        else:
            changes.update({k: v for k, v in _visit_changes(arguments).items() if k == "notes"})
        visit = await services.visits.update_visit(visit_id, build_model(VisitUpdate, **changes))
        if visit is None:
            raise _not_found("Visit", visit_id)
        grade = f", graded {visit.grade}/5" if visit.grade else ""
        return {"id": visit.id, "message": f"Visit to {visit.place.name} marked {visit.status}{grade}"}

    if command == "delete":
        visit_id = require_int(arguments, "id")
        if not await services.visits.delete_visit(visit_id):
            raise _not_found("Visit", visit_id)
        return {"message": f"Visit {visit_id} deleted"}

    raise _bad_request(f"Unknown visit command: {command}")
