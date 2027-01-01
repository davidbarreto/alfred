"""The `show` command: concerts, stage and cinema found or booked (docs/modules/culture.md)."""
import logging
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, status

from app.assistant.commands.handlers._city import city_id_from
from app.assistant.commands.handlers._utils import build_model, optional_int, parse_bool, parse_int, require_int
from app.features.culture.budget.service import CultureBudgetService
from app.features.culture.events.schemas import (
    EventAttend, EventBook, EventCreate, EventFilters, EventUpdate,
)
from app.features.culture.events.service import (
    EventConflictError, EventNotFoundError, EventService, EventValidationError,
)
from app.features.location.cities.service import CityService
from app.features.location.errors import LocationConflictError, LocationNotFoundError, LocationValidationError

logger = logging.getLogger(__name__)

# argument -> schema field, shared by add and update
_FIELDS = {
    "title": "title", "category": "category", "date": "starts_on", "time": "start_time", "until": "ends_on",
    "venue": "venue_name", "on_sale": "on_sale_at", "book_by": "book_by", "price": "price_eur",
    "seen": "price_seen_on", "url": "url", "reason": "reason",
}
_LOWERED = ("category",)
_STATUSES = ("active", "new", "interested", "booked", "dismissed", "all")
_OUTCOMES = ("upcoming", "ask", "attended", "missed")


@dataclass(frozen=True)
class ShowServices:
    events: EventService
    budget: CultureBudgetService
    cities: CityService


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _text(arguments: dict[str, Any], key: str) -> str | None:
    value = arguments.get(key)
    return None if value is None else str(value).strip() or None


def _choice(arguments: dict[str, Any], key: str, allowed: tuple[str, ...]) -> str | None:
    value = (_text(arguments, key) or "").lower() or None
    if value is not None and value not in allowed:
        raise _bad_request(f"{key} must be one of {', '.join(allowed)}")
    return value


async def _fields(arguments: dict[str, Any], services: ShowServices) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, field in _FIELDS.items():
        value = _text(arguments, key)
        if value is not None:
            fields[field] = value.lower() if key in _LOWERED else value
    if (performers := _text(arguments, "performers")) is not None:
        fields["performers"] = performers.split(",")
    city_id = await city_id_from(arguments, services.cities, create=True)
    if city_id is not None:
        fields["city_id"] = city_id
    return fields


def _filters(arguments: dict[str, Any]) -> EventFilters:
    past = parse_bool(arguments["past"], "past") if arguments.get("past") not in (None, "") else None
    dates = build_model(
        EventUpdate, starts_on=_text(arguments, "date_from"), ends_on=_text(arguments, "date_to"),
    )
    category = build_model(EventUpdate, category=(_text(arguments, "category") or "").lower() or None).category
    outcome = _choice(arguments, "outcome", _OUTCOMES)
    return EventFilters(
        status=_choice(arguments, "status", _STATUSES) or ("booked" if outcome else "active"),
        category=category, city=_text(arguments, "city"), date_from=dates.starts_on, date_to=dates.ends_on,
        outcome=outcome, past=past, limit=min(max(optional_int(arguments, "limit", 100), 1), 500),
    )


async def handle_show(command: str, arguments: dict[str, Any], services: ShowServices) -> Any:
    logger.debug("handle_show: command=%s args_keys=%s", command, list(arguments.keys()))
    try:
        return await _run(command, arguments, services)
    except (EventNotFoundError, LocationNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except (EventConflictError, LocationConflictError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except (EventValidationError, LocationValidationError) as exc:
        raise _bad_request(str(exc))


async def _run(command: str, arguments: dict[str, Any], services: ShowServices) -> Any:
    events = services.events
    if command == "list":
        return [e.model_dump(mode="json") for e in await events.get_events(_filters(arguments))]
    if command == "budget":
        budget = await services.budget.get_budget(parse_int(arguments.get("year"), "year"), include_travel=True)
        return budget.model_dump(mode="json")
    if command == "add":
        fields = await _fields(arguments, services)
        for key in ("source", "status"):
            if (value := _text(arguments, key)) is not None:
                fields[key] = value.lower()
        if (reason := _text(arguments, "dismissed_reason")) is not None:
            fields["dismissed_reason"] = reason
        if "category" not in fields or "starts_on" not in fields:
            raise _bad_request("category and date are required")
        return (await events.add_event(build_model(EventCreate, **fields))).model_dump(mode="json")

    if command not in ("get", "update", "interested", "dismiss", "book", "attend", "miss"):
        raise _bad_request(f"Unknown show command: {command}")
    event_id = require_int(arguments, "id")
    if command == "get":
        result = await events.get_event(event_id)
    elif command == "update":
        fields = await _fields(arguments, services)
        if (grade := parse_int(arguments.get("grade"), "grade")) is not None:
            fields["show_grade"] = grade
        if not fields:
            raise _bad_request("Nothing to update")
        result = await events.update_event(event_id, build_model(EventUpdate, **fields))
    elif command == "interested":
        result = await events.mark_interested(event_id)
    elif command == "dismiss":
        result = await events.dismiss(event_id, _text(arguments, "reason"))
    elif command == "book":
        result = await events.book(event_id, build_model(
            EventBook, date=_text(arguments, "date"), start_time=_text(arguments, "time"),
            venue_name=_text(arguments, "venue"), price_eur=_text(arguments, "price"),
            timezone=_text(arguments, "timezone"),
        ))
    elif command == "attend":
        result = await events.attend(event_id, build_model(
            EventAttend, show_grade=parse_int(arguments.get("grade"), "grade"),
            venue_grade=parse_int(arguments.get("venue_grade"), "venue_grade"),
        ))
    else:
        result = await events.miss(event_id)
    return result.model_dump(mode="json")
