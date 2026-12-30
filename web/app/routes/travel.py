import asyncio
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import app.client as api
from app.config import get_settings
from app.routes.travel_ideas import IDEAS_PREVIEW
from app.shared.forward import forward, safe_get
from app.shared.link_groups import LINK_KINDS, LINKS_PREVIEW, link_groups
from app.shared.map_csv import map_csv_response
from app.shared.timezone import local_today
from app.templates_config import templates

router = APIRouter(prefix="/travel")

_PAGE_SIZE = 20
# The trip page shows this many timeline steps; the rest are on /travel/{id}/timeline.
_TIMELINE_PREVIEW = 8
_STATUSES = {"current": "Upcoming & ongoing", "upcoming": "Upcoming", "ongoing": "Ongoing", "past": "Past", "all": "All"}
_WARNING_PREVIEW = 5
_PLACE_KINDS = ["hotel", "restaurant", "cafe", "activity", "museum", "attraction", "shop", "other"]
_LEG_MODES = ["flight", "train", "bus", "ferry", "car", "other"]
_TRAVELER_NEEDS = ["wheelchair", "stroller", "limited_walking", "no_stairs", "heat_sensitive", "no_heights"]
# Suggestions for the time zone fields; any IANA name can still be typed.
_ZONES = [
    "Europe/Lisbon", "Europe/London", "Europe/Madrid", "Europe/Paris", "Europe/Berlin", "Europe/Rome",
    "Europe/Stockholm", "Europe/Helsinki", "Europe/Athens", "Europe/Istanbul", "America/New_York",
    "America/Sao_Paulo", "America/Argentina/Buenos_Aires", "Asia/Dubai", "Asia/Tokyo", "UTC",
]


def _link_kind(kind: str) -> str:
    """Only the three linkable kinds reach the backend path."""
    if kind not in ("legs", "stays", "visits"):
        raise HTTPException(status_code=404)
    return kind


def _pagination(items: list, offset: int) -> tuple[list, bool, bool]:
    has_next = len(items) > _PAGE_SIZE
    return items[:_PAGE_SIZE], has_next, offset > 0


def _int_param(raw: str | None, default: int = 0) -> int:
    try:
        return max(0, int(raw)) if raw not in (None, "") else default
    except ValueError:
        return default


# The trip list filters are remembered in a cookie, so /travel opens with the last ones used.
_FILTER_COOKIE = "travel_trip_filters"
_FILTER_COOKIE_MAX_AGE = 60 * 60 * 24 * 365
_FILTER_KEYS = ("status", "tag", "tags", "q", "date_from", "date_to", "city", "country")


def _filter_source(request: Request) -> dict[str, list[str]]:
    """The query's filters; without any, the remembered ones."""
    params = request.query_params
    if any(key in params for key in _FILTER_KEYS):
        return {key: params.getlist(key) for key in _FILTER_KEYS}
    return parse_qs(request.cookies.get(_FILTER_COOKIE) or "")


def _filters(request: Request) -> dict:
    source = _filter_source(request)

    def first(key: str) -> str:
        return ((source.get(key) or [""])[0] or "").strip()

    # The chip input sends one comma-separated "tags"; pagination links repeat "tag".
    tags = [t for t in source.get("tag", []) if t]
    for raw in source.get("tags", []):
        tags += [t.strip() for t in raw.split(",") if t.strip()]
    status = first("status") or "current"
    return {
        "status": status if status in _STATUSES else "current",
        "tags": list(dict.fromkeys(tags)),
        "q": first("q"),
        "date_from": first("date_from"),
        "date_to": first("date_to"),
        "city": first("city"),
        "country": first("country"),
    }


def _filter_query(filters: dict) -> str:
    query = [("status", filters["status"]), ("q", filters["q"]), ("date_from", filters["date_from"]),
             ("date_to", filters["date_to"]), ("city", filters["city"]), ("country", filters["country"]),
             *[("tag", t) for t in filters["tags"]]]
    return urlencode([(k, v) for k, v in query if v])


def _remember_filters(response: HTMLResponse, filters: dict) -> HTMLResponse:
    response.set_cookie(_FILTER_COOKIE, _filter_query(filters), max_age=_FILTER_COOKIE_MAX_AGE,
                        httponly=True, samesite="lax")
    return response


def _list_context(request: Request, trips: list | None, offset: int, filters: dict) -> dict:
    page, has_next, has_prev = _pagination(trips or [], offset)
    return {
        "trips": page,
        "available": trips is not None,
        "offset": offset,
        "has_next": has_next,
        "has_prev": has_prev,
        "page_size": _PAGE_SIZE,
        "query": _filter_query(filters),
    }


async def _fetch_trips(filters: dict, offset: int) -> list | None:
    params: list[tuple[str, object]] = [("status", filters["status"]), ("limit", _PAGE_SIZE + 1), ("offset", offset)]
    params += [("tag", t) for t in filters["tags"]]
    for key in ("q", "date_from", "date_to", "city", "country"):
        if filters[key]:
            params.append((key, filters[key]))
    return await safe_get("/travel/trips", params=params)


@router.get("", response_class=HTMLResponse)
async def trips_page(request: Request):
    filters = _filters(request)
    trips = await _fetch_trips(filters, 0)
    tags = await safe_get("/travel/tags", default=[])
    finance_tags = await safe_get("/finance/tags", default=[])
    settings = await safe_get("/travel/settings")
    ideas = await safe_get("/travel/ideas", params={"limit": 500}, default=[])
    locations = await safe_get("/travel/trips/locations", default={"cities": [], "countries": []})
    context = _list_context(request, trips, 0, filters)
    response = templates.TemplateResponse(request, "travel.html", {
        **context, "filters": filters, "statuses": _STATUSES, "all_tags": [t["name"] for t in tags or []],
        "finance_tags": [t["name"] for t in finance_tags or []],
        "settings": settings, "locations": locations,
        "ideas": ideas[:IDEAS_PREVIEW], "ideas_total": len(ideas),
    })
    return _remember_filters(response, filters)


@router.get("/list", response_class=HTMLResponse)
async def trips_list(request: Request):
    filters = _filters(request)
    offset = _int_param(request.query_params.get("offset"))
    trips = await _fetch_trips(filters, offset)
    response = templates.TemplateResponse(request, "_travel_trips_list.html", _list_context(request, trips, offset, filters))
    return _remember_filters(response, filters)


# The insights page remembers its filters (include upcoming, tags) the same way as the trip list.
_INSIGHTS_COOKIE = "travel_insights_filters"
_INSIGHTS_KEYS = ("upcoming", "tag", "tags")
# Legs by mode and spend by kind keep this order in the charts; other spend kinds follow, by name.
_SPEND_KIND_ORDER = ["flight", "train", "bus", "ferry", "car", "lodging"]


def _insights_filters(request: Request) -> dict:
    params = request.query_params
    if any(key in params for key in _INSIGHTS_KEYS):
        source = {key: params.getlist(key) for key in _INSIGHTS_KEYS}
    else:
        source = parse_qs(request.cookies.get(_INSIGHTS_COOKIE) or "")
    tags = [t for t in source.get("tag", []) if t]
    for raw in source.get("tags", []):
        tags += [t.strip() for t in raw.split(",") if t.strip()]
    upcoming = (source.get("upcoming") or [""])[0].strip().lower() in ("1", "true", "on", "yes")
    return {"upcoming": upcoming, "tags": list(dict.fromkeys(tags))}


def _insights_query(filters: dict) -> str:
    query = ([("upcoming", "1")] if filters["upcoming"] else []) + [("tag", t) for t in filters["tags"]]
    return urlencode(query)


def _insights_charts(years: list[dict]) -> dict:
    """Chart.js series per year, from the backend's per-year figures (spend as floats in EUR)."""
    modes = _LEG_MODES
    kinds = {k for y in years for k in (y["spend"]["by_kind"] or {})}
    ordered = [k for k in _SPEND_KIND_ORDER if k in kinds] + sorted(kinds - set(_SPEND_KIND_ORDER))
    return {
        "years": [y["year"] for y in years],
        "trips": [y["trips"] for y in years],
        "days": [y["days"] for y in years],
        "cities": [y["cities"] for y in years],
        "new_cities": [y["new_cities"] for y in years],
        "countries": [y["countries"] for y in years],
        "new_countries": [y["new_countries"] for y in years],
        "places": [y["places_visited"] for y in years],
        # Lists of [name, values], not dicts: tojson sorts dict keys and the order matters here.
        "legs": [[m, [y["legs_by_mode"].get(m, 0) for y in years]] for m in modes
                 if any(y["legs_by_mode"].get(m, 0) for y in years)],
        "spend": [[k, [float(y["spend"]["by_kind"].get(k, 0)) for y in years]] for k in ordered],
        "tagged": [float(y["spend"]["tagged_eur"]) for y in years],
        "spend_total": [float(y["spend"]["total_eur"]) for y in years],
    }


@router.get("/insights", response_class=HTMLResponse)
async def insights_page(request: Request):
    """Travel history as charts per year (trips, cities, countries, places, legs, spend) and all-time tiles."""
    filters = _insights_filters(request)
    params: list[tuple[str, object]] = [("include_upcoming", "true" if filters["upcoming"] else "false")]
    params += [("tag", t) for t in filters["tags"]]
    insights = await safe_get("/travel/trips/insights", params=params)
    tags = await safe_get("/travel/tags", default=[])
    years = (insights or {}).get("years") or []
    tag_query = urlencode([("tag", t) for t in filters["tags"]])
    response = templates.TemplateResponse(request, "travel_insights.html", {
        "insights": insights,
        "years": years,
        "totals": (insights or {}).get("totals"),
        "charts": _insights_charts(years),
        "filters": filters,
        "all_tags": [t["name"] for t in tags or []],
        "trips_query": "status=all" + (f"&{tag_query}" if tag_query else ""),
    })
    response.set_cookie(_INSIGHTS_COOKIE, _insights_query(filters), max_age=_FILTER_COOKIE_MAX_AGE,
                        httponly=True, samesite="lax")
    return response


# Writes proxy to the backend and relay its error message. Static paths come before "/{trip_id}".

@router.get("/transactions/{transaction_id}/detail", response_class=HTMLResponse)
async def transaction_detail(transaction_id: int, request: Request):
    """A finance transaction's details as a partial, for the modal on the unlinked charges."""
    transaction = await safe_get(f"/finance/transactions/{transaction_id}")
    if transaction is None:
        return HTMLResponse('<p class="text-sm text-red-600">Could not load the transaction.</p>', status_code=502)
    accounts = await safe_get("/finance/accounts", default=[])
    categories = await safe_get("/finance/categories", default=[])
    return templates.TemplateResponse(request, "_travel_tx_detail.html", {
        "t": transaction,
        "account": next((a["name"] for a in accounts or [] if a["id"] == transaction["account_id"]), None),
        "category": next((c["name"] for c in categories or [] if c["id"] == transaction.get("category_id")), None),
    })


_TX_EDITABLE = ("amount", "date", "type", "account_id", "category_id", "merchant", "description", "note", "tags")


@router.get("/transactions/{transaction_id}/edit", response_class=HTMLResponse)
async def transaction_edit_form(transaction_id: int, request: Request):
    """The edit form for a finance transaction, loaded into the modal on the unlinked charges."""
    transaction = await safe_get(f"/finance/transactions/{transaction_id}")
    if transaction is None:
        return HTMLResponse('<p class="text-sm text-red-600">Could not load the transaction.</p>', status_code=502)
    return templates.TemplateResponse(request, "_travel_tx_edit.html", {
        "t": transaction,
        "accounts": await safe_get("/finance/accounts", default=[]) or [],
        "categories": await safe_get("/finance/categories", default=[]) or [],
        "tags": await safe_get("/finance/tags", default=[]) or [],
    })


@router.patch("/transactions/{transaction_id}")
async def update_transaction(transaction_id: int, request: Request):
    """Save an edit made from the trip page; only the form's fields are forwarded, the rest stays untouched."""
    body = await request.json()
    payload = {key: body[key] for key in _TX_EDITABLE if key in body}
    if "date" in payload:
        payload["date"] = f"{payload['date']}T00:00:00"
    return await forward(api.patch(f"/finance/transactions/{transaction_id}", json=payload), "Could not save the transaction.")


@router.post("/trips/{trip_id}/checklist")
async def generate_checklist(trip_id: int):
    return await forward(api.post(f"/travel/trips/{trip_id}/checklist"), "Could not create the checklist tasks.")


@router.get("/transactions/search")
async def search_transactions(q: str = ""):
    """Finance transactions matching a free-text search, for the link dialog."""
    if not q.strip():
        return JSONResponse([])
    found = await safe_get("/finance/transactions", params={"search": q.strip(), "limit": 10})
    if found is None:
        return JSONResponse({"error": "Could not search transactions."}, status_code=502)
    return JSONResponse(found)


@router.get("/links/{kind}/{entity_id}")
async def get_links(kind: str, entity_id: int):
    return await forward(api.get(f"/travel/{_link_kind(kind)}/{entity_id}/transactions"), "Could not load the transactions.")


@router.post("/links/{kind}/{entity_id}")
async def create_link(kind: str, entity_id: int, request: Request):
    return await forward(
        api.post(f"/travel/{_link_kind(kind)}/{entity_id}/transactions", json=await request.json()),
        "Could not link the transaction.",
    )


@router.delete("/links/{kind}/{entity_id}/{transaction_id}")
async def delete_link(kind: str, entity_id: int, transaction_id: int):
    return await forward(
        api.delete(f"/travel/{_link_kind(kind)}/{entity_id}/transactions/{transaction_id}"),
        "Could not unlink the transaction.",
    )


@router.get("/trips/{trip_id}/default-tags/preview")
async def preview_default_tags(trip_id: int, before: int = 0, after: int = 0):
    return await forward(
        api.get(f"/travel/trips/{trip_id}/default-tags/preview", params={"before": before, "after": after}),
        "Could not list the expenses.",
    )


@router.post("/trips/{trip_id}/apply-default-tags")
async def apply_default_tags(trip_id: int, request: Request):
    return await forward(
        api.post(f"/travel/trips/{trip_id}/apply-default-tags", json=await request.json()), "Could not tag the expenses.",
    )


@router.post("/trips/{trip_id}/visits/move")
async def move_visits(trip_id: int, request: Request):
    return await forward(
        api.post(f"/travel/trips/{trip_id}/visits/move", json=await request.json()), "Could not move the visits.",
    )


@router.get("/trips/{trip_id}/calendar-events")
async def calendar_events(trip_id: int):
    return await forward(api.get(f"/travel/trips/{trip_id}/calendar-events"), "Could not read the calendar.")


@router.post("/trips")
async def create_trip(request: Request):
    return await forward(api.post("/travel/trips", json=await request.json()), "Could not create the trip.")


@router.patch("/trips/{trip_id}")
async def update_trip(trip_id: int, request: Request):
    return await forward(api.patch(f"/travel/trips/{trip_id}", json=await request.json()), "Could not update the trip.")


@router.delete("/trips/{trip_id}")
async def delete_trip(trip_id: int):
    return await forward(api.delete(f"/travel/trips/{trip_id}"), "Could not delete the trip.")


@router.post("/travelers")
async def create_traveler(request: Request):
    return await forward(api.post("/travel/travelers", json=await request.json()), "Could not add the traveller.")


@router.patch("/travelers/{traveler_id}")
async def update_traveler(traveler_id: int, request: Request):
    return await forward(
        api.patch(f"/travel/travelers/{traveler_id}", json=await request.json()), "Could not update the traveller.",
    )


@router.delete("/travelers/{traveler_id}")
async def delete_traveler(traveler_id: int):
    return await forward(api.delete(f"/travel/travelers/{traveler_id}"), "Could not delete the traveller.")


@router.post("/legs")
async def create_leg(request: Request):
    return await forward(api.post("/travel/legs", json=await request.json()), "Could not add the leg.")


@router.patch("/legs/{leg_id}")
async def update_leg(leg_id: int, request: Request):
    return await forward(api.patch(f"/travel/legs/{leg_id}", json=await request.json()), "Could not update the leg.")


@router.delete("/legs/{leg_id}")
async def delete_leg(leg_id: int):
    return await forward(api.delete(f"/travel/legs/{leg_id}"), "Could not delete the leg.")


@router.post("/stays")
async def create_stay(request: Request):
    return await forward(api.post("/travel/stays", json=await request.json()), "Could not add the stay.")


@router.patch("/stays/{stay_id}")
async def update_stay(stay_id: int, request: Request):
    return await forward(api.patch(f"/travel/stays/{stay_id}", json=await request.json()), "Could not update the stay.")


@router.delete("/stays/{stay_id}")
async def delete_stay(stay_id: int):
    return await forward(api.delete(f"/travel/stays/{stay_id}"), "Could not delete the stay.")


@router.get("/cities/search")
async def search_cities(q: str = ""):
    """Cities matching a name, for the leg form's city picker."""
    found = await safe_get("/location/cities", params={"q": q.strip()} if q.strip() else None)
    if found is None:
        return JSONResponse({"error": "Could not search cities."}, status_code=502)
    return JSONResponse(found)


@router.post("/cities")
async def create_city(request: Request):
    return await forward(api.post("/location/cities", json=await request.json()), "Could not create the city.")


# "/cities..." and "/countries..." are registered before "/{trip_id}" so they are never read as a trip id.
# Travel's old city and country tables are the Places tabs now.

@router.get("/cities")
async def cities_redirect():
    return RedirectResponse("/places/cities", status_code=301)


@router.get("/countries")
async def countries_redirect():
    return RedirectResponse("/places/countries", status_code=301)


@router.post("/cities/{city_id}/links")
async def create_city_link(city_id: int, request: Request):
    return await forward(api.post(f"/travel/cities/{city_id}/links", json=await request.json()), "Could not add the link.")


@router.post("/countries/{country_id}/links")
async def create_country_link(country_id: int, request: Request):
    return await forward(api.post(f"/travel/countries/{country_id}/links", json=await request.json()), "Could not add the link.")


# The city and country pages moved to the Places section; these keep old links working.

@router.get("/cities/{city_id}")
async def city_redirect(city_id: int):
    return RedirectResponse(f"/places/cities/{city_id}", status_code=301)


@router.get("/cities/{city_id}/{rest:path}")
async def city_sub_redirect(city_id: int, rest: str):
    return RedirectResponse(f"/places/cities/{city_id}/{rest}" if rest in ("trips", "links") else f"/places/cities/{city_id}", status_code=301)


@router.get("/countries/{country_id}")
async def country_redirect(country_id: int):
    return RedirectResponse(f"/places/countries/{country_id}", status_code=301)


@router.get("/countries/{country_id}/{rest:path}")
async def country_sub_redirect(country_id: int, rest: str):
    return RedirectResponse(f"/places/countries/{country_id}/{rest}" if rest in ("trips", "links") else f"/places/countries/{country_id}", status_code=301)


@router.post("/places")
async def create_place(request: Request):
    return await forward(api.post("/travel/places", json=await request.json()), "Could not create the place.")


# The place pages moved to the Places section (/places); these keep old links working.

@router.get("/places")
async def places_redirect():
    return RedirectResponse("/places?view=visited", status_code=301)


@router.get("/places/{place_id}")
async def place_redirect(place_id: int):
    return RedirectResponse(f"/places/{place_id}", status_code=301)


@router.get("/places/{place_id}/links")
async def place_links_redirect(place_id: int):
    return RedirectResponse(f"/places/{place_id}/links", status_code=301)


@router.post("/visits")
async def create_visit(request: Request):
    return await forward(api.post("/travel/visits", json=await request.json()), "Could not add the visit.")


@router.patch("/visits/{visit_id}")
async def update_visit(visit_id: int, request: Request):
    return await forward(api.patch(f"/travel/visits/{visit_id}", json=await request.json()), "Could not update the visit.")


@router.delete("/visits/{visit_id}")
async def delete_visit(visit_id: int, delete_event: bool = False):
    path = f"/travel/visits/{visit_id}" + ("?delete_event=true" if delete_event else "")
    return await forward(api.delete(path), "Could not delete the visit.")


@router.post("/trips/{trip_id}/links")
async def create_trip_link(trip_id: int, request: Request):
    return await forward(api.post(f"/travel/trips/{trip_id}/links", json=await request.json()), "Could not add the link.")


@router.post("/places/{place_id}/links")
async def create_place_link(place_id: int, request: Request):
    return await forward(api.post(f"/travel/places/{place_id}/links", json=await request.json()), "Could not add the link.")


@router.get("/web-links/place/{place_id}")
async def place_web_links(place_id: int):
    return await forward(api.get(f"/travel/places/{place_id}/links"), "Could not read the place's links.")


@router.patch("/web-links/{link_id}")
async def update_web_link(link_id: int, request: Request):
    return await forward(api.patch(f"/travel/links/{link_id}", json=await request.json()), "Could not update the link.")


@router.delete("/web-links/{link_id}")
async def delete_web_link(link_id: int):
    return await forward(api.delete(f"/travel/links/{link_id}"), "Could not delete the link.")


async def _current_trip_id() -> int | None:
    """The ongoing trip, else the next upcoming one (the list is ordered by start date)."""
    for status in ("ongoing", "upcoming"):
        trips = await safe_get("/travel/trips", params=[("status", status), ("limit", 1)])
        if trips:
            return trips[0]["id"]
    return None


# The "current trip" pages render in place rather than redirect, so the address that gets bookmarked, shared or put
# on a home screen keeps meaning "whichever trip is current".
_CURRENT = "/travel/current"


@router.get("/current", response_class=HTMLResponse)
async def current_trip_page(request: Request):
    """The trip happening now, else the next one, else the trip list."""
    trip_id = await _current_trip_id()
    return await _trip_page(trip_id, request, _CURRENT) if trip_id else RedirectResponse("/travel", status_code=302)


@router.get("/current/today", response_class=HTMLResponse)
async def current_trip_today_page(request: Request, day: str | None = None):
    """The same for the Today page, the one to keep on the phone's home screen during a trip."""
    trip_id = await _current_trip_id()
    return await _today_page(trip_id, request, _CURRENT, day) if trip_id else RedirectResponse("/travel", status_code=302)


@router.get("/current/timeline", response_class=HTMLResponse)
async def current_trip_timeline_page(request: Request, day: str | None = None, city: str | None = None):
    trip_id = await _current_trip_id()
    return await _timeline_page(trip_id, request, _CURRENT, day, city) if trip_id else RedirectResponse("/travel", status_code=302)


@router.get("/{trip_id}/map.csv")
async def trip_map_csv(trip_id: int, scope: str = "all"):
    """The trip's pins as a CSV that Google My Maps imports (it geocodes the Address column).

    scope=planned/visited/missed keeps only pins with that status; anything else means all.
    """
    scope = scope if scope in ("planned", "visited", "missed") else "all"
    data = await safe_get(f"/travel/trips/{trip_id}/map", params={"scope": scope})
    if data is None:
        return RedirectResponse(f"/travel/{trip_id}", status_code=302)
    rows = ([p["name"], p["address"], p["category"], p["status"], p["description"] or ""] for p in data["points"])
    filename = f"trip-{trip_id}-map{'' if scope == 'all' else '-' + scope}.csv"
    return map_csv_response(["Name", "Address", "Category", "Status", "Description"], rows, filename)


def _group_by_day(items: list[dict]) -> dict[str, list]:
    days: dict[str, list] = {}
    for item in items:
        days.setdefault(item["local"][:10], []).append(item)
    return days


@router.get("/{trip_id}/links", response_class=HTMLResponse)
async def trip_links_page(trip_id: int, request: Request):
    trip = await safe_get(f"/travel/trips/{trip_id}")
    if trip is None:
        return RedirectResponse("/travel", status_code=302)
    links = await safe_get(f"/travel/trips/{trip_id}/links", default=[])
    return templates.TemplateResponse(request, "travel_links.html", {
        "owner_kind": "trip", "owner_id": trip_id, "owner_name": trip["name"], "back_url": f"/travel/{trip_id}",
        "web_links": links, "link_kinds": LINK_KINDS,
    })


def _number(value: str | None) -> int | None:
    return int(value) if value and value.isdigit() else None


def _trip_dates(trip: dict) -> list[str]:
    start, end = date.fromisoformat(trip["start_date"]), date.fromisoformat(trip["end_date"])
    return [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


def _mark_next(items: list[dict]) -> list[dict]:
    """A copy of the rows with the next thing still to happen flagged (untimed and marked visits never are)."""
    now = datetime.now(timezone.utc)
    upcoming = (
        i for i, item in enumerate(items)
        if item.get("timed", True) and item.get("status") in (None, "planned") and datetime.fromisoformat(item["at"]) >= now
    )
    found = next(upcoming, None)
    return [{**item, "is_next": i == found} for i, item in enumerate(items)]


def _timeline_cities(items: list[dict]) -> list[dict]:
    """The cities the rows touch, in order of first appearance."""
    cities: dict[int, dict] = {}
    for item in items:
        for city in (item.get("city"), item.get("to_city")):
            if city:
                cities.setdefault(city["id"], city)
    return list(cities.values())


def _city_sections(items: list[dict], dates: list[str]) -> list[dict]:
    """Consecutive rows of one city, in visit order (a city returned to gets a second section).

    A row with no known city stays in the section it falls in.
    """
    sections: list[dict] = []
    for item in items:
        city = item.get("city")
        current = sections[-1] if sections else None
        if current is None or (city and current["city"] and city["id"] != current["city"]["id"]):
            sections.append({"city": city, "items": [item]})
        else:
            current["city"] = current["city"] or city
            current["items"].append(item)
    for section in sections:
        numbers = sorted({dates.index(i["local"][:10]) + 1 for i in section["items"] if i["local"][:10] in dates})
        first, last = (numbers[0], numbers[-1]) if numbers else (None, None)
        section["span"] = "" if first is None else f"day {first}" if first == last else f"days {first}\u2013{last}"
        section["days"] = _group_by_day(section.pop("items"))
    return sections


async def _timeline_page(trip_id: int, request: Request, base: str, day: str | None, city: str | None):
    trip = await safe_get(f"/travel/trips/{trip_id}")
    if trip is None:
        return RedirectResponse("/travel", status_code=302)
    dates = _trip_dates(trip)
    today = local_today().isoformat()
    items = _mark_next(trip["timeline"])
    cities = _timeline_cities(items)
    day_number = _number(day) if _number(day) in range(1, len(dates) + 1) else None
    city_id = _number(city) if _number(city) in {c["id"] for c in cities} else None
    if day_number:
        items = [i for i in items if i["local"][:10] == dates[day_number - 1]]
    if city_id:
        items = [i for i in items if city_id in ((i.get("city") or {}).get("id"), (i.get("to_city") or {}).get("id"))]
    # A filtered city is one list: its arrival and departure rows belong together.
    sections = [{"city": None, "span": "", "days": _group_by_day(items)}] if city_id else _city_sections(items, dates)
    unfiltered = not day_number and not city_id
    return templates.TemplateResponse(request, "travel_timeline.html", {
        "trip": trip, "base": base, "sections": sections if items else [], "today": today, "cities": cities,
        "day_number": day_number, "day_date": dates[day_number - 1] if day_number else None, "day_count": len(dates),
        "today_number": dates.index(today) + 1 if today in dates else None, "city_id": city_id,
        # Opening during the trip: earlier days are folded and the page scrolls to the next step.
        "fold_before": today if unfiltered and today in dates else None,
        "undated_count": sum(1 for v in trip["visits"] if not v["visit_date"] and v["status"] != "missed"),
    })


@router.get("/{trip_id}/timeline", response_class=HTMLResponse)
async def timeline_page(trip_id: int, request: Request, day: str | None = None, city: str | None = None):
    return await _timeline_page(trip_id, request, f"/travel/{trip_id}", day, city)


_PRINT_KINDS = {"leg", "arrival", "check_in", "check_out", "visit"}


def _print_days(trip: dict) -> dict[str, list[dict]]:
    """The timeline (without "leave home") as printable rows per local day."""
    rows: dict[str, list[dict]] = {}
    for item in trip["timeline"]:
        kind = item["kind"]
        if kind not in _PRINT_KINDS:
            continue
        booking = f"Booking {item['booking_ref']}" if item.get("booking_ref") else None
        subtitle = item.get("subtitle") if kind in ("leg", "visit") else None
        rows.setdefault(item["local"][:10], []).append({
            "time": item["local"][11:16] if item.get("timed", True) else "",
            "title": item["title"],
            "detail": " \u00b7 ".join(p for p in (subtitle, item.get("address"), booking) if p) or None,
            "link": item.get("links", {}).get("map") if kind != "leg" else None,
        })
    return dict(sorted(rows.items()))


@router.get("/{trip_id}/print", response_class=HTMLResponse)
async def print_page(trip_id: int, request: Request):
    trip = await safe_get(f"/travel/trips/{trip_id}", params={"all_visits": "true"})
    if trip is None:
        return RedirectResponse("/travel", status_code=302)
    return templates.TemplateResponse(request, "travel_print.html", {"trip": trip, "days": _print_days(trip)})


_WARNING_LABELS = {
    "long_wait_before_check_in": "Long wait before check-in", "tight_connection": "Tight connections",
    "arrives_after_check_out": "Arrives after check-out", "overlapping_legs": "Overlapping legs",
    "uncovered_night": "Nights without a stay", "no_return_leg": "No way back",
    "visit_before_arrival": "Visits before arrival", "visit_after_departure": "Visits after departure",
    "visit_overlaps_leg": "Visits during a trip leg", "visit_without_stay": "Visits without a stay",
    "too_many_visits": "Busy days", "no_calendar_event": "Visits without a calendar event",
    "linked_event_mismatch": "Calendar event differs", "linked_event_not_updated": "Calendar event not updated", "leg_not_paid": "Legs not bought yet", "outside_trip_dates": "Outside the trip dates",
    "broken_leg_chain": "Legs that do not connect", "overlapping_stays": "Overlapping stays", "stay_not_paid": "Stays not paid yet",
    "no_booking_reference": "Missing booking references", "visits_overlap": "Visits that overlap",
    "checklist_not_generated": "Checklist not generated",
    "visit_age_restricted": "Too young for a visit", "visit_not_step_free": "Visits that are not step-free",
    "visit_no_stroller": "Visits with no strollers", "visit_high_effort": "Visits that are a lot of effort",
    "visit_weather_exposed": "Outdoor visits in bad weather", "day_effort_high": "Days that ask too much",
}


def _warning_groups(warnings: list[dict]) -> list[dict]:
    """Warnings grouped by kind, in order of first appearance."""
    groups: dict[str, dict] = {}
    for warning in warnings:
        kind = warning["kind"]
        group = groups.setdefault(kind, {"kind": kind, "label": _WARNING_LABELS.get(kind, kind), "items": []})
        group["items"].append(warning)
    return list(groups.values())


def _empty_days(trip: dict) -> list[str]:
    """Days of an upcoming or ongoing trip with no visit at all, as ISO dates (capped, to keep the hint short)."""
    if trip["status"] == "past":
        return []
    try:
        start, end = date.fromisoformat(trip["start_date"]), date.fromisoformat(trip["end_date"])
    except (KeyError, ValueError):
        return []
    planned = {v["visit_date"] for v in trip["visits"]}
    days = [start + timedelta(days=i) for i in range(min((end - start).days + 1, 31))]
    return [d.isoformat() for d in days if d.isoformat() not in planned]


def _trip_when(trip: dict) -> str:
    """A short "where are we" label: "Day 3 of 7", "In 12 days", "Tomorrow", "Ended 3 days ago" (empty when the dates are unusable)."""
    try:
        start, end = date.fromisoformat(trip["start_date"]), date.fromisoformat(trip["end_date"])
    except (KeyError, ValueError):
        return ""
    today = local_today()
    if start <= today <= end:
        return f"Day {(today - start).days + 1} of {(end - start).days + 1}"
    if today < start:
        days = (start - today).days
        return "Tomorrow" if days == 1 else f"In {days} days"
    days = (today - end).days
    return "Ended yesterday" if days == 1 else f"Ended {days} days ago"


def _countdown(minutes: int | None) -> str:
    if minutes is None:
        return ""
    hours, rest = divmod(minutes, 60)
    if hours >= 24:
        return f"in {hours // 24} d {hours % 24} h"
    return f"in {hours} h {rest:02d} min" if hours else f"in {rest} min"


def _shown_date(dates: list[str], today: str, has_rows_today: bool, day_number: int | None) -> str:
    """The day the Today page shows: the one asked for, else today, else the trip's first (last once it is over).

    Today wins outside the trip dates when something happens on it (leaving the evening before).
    """
    if day_number:
        return dates[day_number - 1]
    if today in dates or has_rows_today:
        return today
    return dates[0] if today < dates[0] else dates[-1]


async def _today_page(trip_id: int, request: Request, base: str, day: str | None):
    view, trip = await asyncio.gather(
        safe_get(f"/travel/trips/{trip_id}/today"),
        safe_get(f"/travel/trips/{trip_id}", params={"all_visits": "true"}),
    )
    if view is None or trip is None:
        return RedirectResponse("/travel", status_code=302)
    dates = _trip_dates(trip)
    today = view["date"]
    number = _number(day) if _number(day) in range(1, len(dates) + 1) else None
    shown = _shown_date(dates, today, any(i["local"][:10] == today for i in trip["timeline"]), number)
    items = [i for i in _mark_next(trip["timeline"]) if i["local"][:10] == shown]
    # A day still to come cannot be marked: the visit has not happened.
    can_mark = shown <= today
    position = dates.index(shown) + 1 if shown in dates else None
    before = sum(1 for d in dates if d < shown)
    after = sum(1 for d in dates if d > shown)
    return templates.TemplateResponse(request, "travel_today.html", {
        "view": view, "countdown": _countdown(view["minutes_until_next"]), "base": base, "items": items,
        "shown": shown, "today": today, "is_today": shown == today, "can_mark": can_mark,
        "to_mark": sum(1 for i in items if i.get("status") == "planned") if can_mark else 0,
        "day_number": position, "day_count": len(dates), "starts_in": (date.fromisoformat(dates[0]) - date.fromisoformat(today)).days,
        "previous_day": before or None, "next_day": len(dates) - after + 1 if after else None,
        "today_in_trip": today in dates,
    })


@router.get("/{trip_id}/today", response_class=HTMLResponse)
async def today_page(trip_id: int, request: Request, day: str | None = None):
    return await _today_page(trip_id, request, f"/travel/{trip_id}", day)


@router.get("/{trip_id}/warnings", response_class=HTMLResponse)
async def warnings_page(trip_id: int, request: Request):
    trip = await safe_get(f"/travel/trips/{trip_id}")
    if trip is None:
        return RedirectResponse("/travel", status_code=302)
    other_events = await safe_get(f"/travel/trips/{trip_id}/other-events", default=[])
    return templates.TemplateResponse(request, "travel_warnings.html", {
        "trip": trip, "groups": _warning_groups(trip["warnings"]), "other_events": other_events or [],
    })


# What a charges page can list: where to fetch the transactions, and where "back" goes.
_CHARGE_SCOPES = {
    "trip": ("/travel/trips/{id}/charges", "/travel/{id}"),
    "place": ("/travel/places/{id}/charges", "/places/{id}"),
    "city": ("/travel/cities/{id}/charges", "/places/cities/{id}"),
    "country": ("/travel/countries/{id}/charges", "/places/countries/{id}"),
    "leg": ("/travel/legs/{id}/transactions", None),
    "stay": ("/travel/stays/{id}/transactions", None),
    "visit": ("/travel/visits/{id}/transactions", None),
}
_CHARGE_PARTS = {"linked": "Linked charges", "tagged": "Tagged, not linked", "overall": "All charges"}


@router.get("/charges", response_class=HTMLResponse)
async def charges_page(request: Request, scope: str, id: int, part: str = "overall", kind: str | None = None, name: str = "", back: str = ""):
    """The transactions that add up to a cost figure. `back` is only followed when it is a portal path."""
    if scope not in _CHARGE_SCOPES or part not in _CHARGE_PARTS:
        raise HTTPException(status_code=404)
    path, back_url = _CHARGE_SCOPES[scope]
    params = {"part": part, **({"kind": kind} if kind else {})} if scope in ("trip", "city", "country") else None
    found = await safe_get(path.format(id=id), params=params)
    if back_url:
        back = back_url.format(id=id)
    elif not back.startswith("/") or back.startswith("//"):
        back = "/travel"
    label = kind or _CHARGE_PARTS[part] if scope in ("trip", "city", "country") else "Linked charges"
    return templates.TemplateResponse(request, "travel_charges.html", {
        "charges": found or {"transactions": [], "cost": None}, "label": label, "name": name, "back_url": back,
    })


@router.get("/{trip_id}/unlinked", response_class=HTMLResponse)
async def unlinked_page(trip_id: int, request: Request):
    trip = await safe_get(f"/travel/trips/{trip_id}")
    if trip is None:
        return RedirectResponse("/travel", status_code=302)
    unlinked = await safe_get(f"/travel/trips/{trip_id}/unlinked-transactions", default=[])
    return templates.TemplateResponse(request, "travel_unlinked.html", {"trip": trip, "unlinked": unlinked or []})


@router.get("/{trip_id}/tagged", response_class=HTMLResponse)
async def tagged_page(trip_id: int, request: Request):
    trip = await safe_get(f"/travel/trips/{trip_id}")
    if trip is None:
        return RedirectResponse("/travel", status_code=302)
    tagged = await safe_get(f"/travel/trips/{trip_id}/tagged-transactions")
    return templates.TemplateResponse(request, "travel_tagged.html", {"trip": trip, "tagged": tagged or {"transactions": [], "cost": None}})


@router.get("/{trip_id}/recap", response_class=HTMLResponse)
async def recap_page(trip_id: int, request: Request):
    recap = await safe_get(f"/travel/trips/{trip_id}/recap")
    if recap is None:
        return RedirectResponse(f"/travel/{trip_id}", status_code=302)
    return templates.TemplateResponse(request, "travel_recap.html", {"recap": recap})


@router.get("/{trip_id}/cards/weather", response_class=HTMLResponse)
async def trip_weather_card(trip_id: int, request: Request):
    """Loaded into the trip page afterwards, like the card below: the page does not wait for it."""
    trip = await safe_get(f"/travel/trips/{trip_id}")
    if trip is None:
        return HTMLResponse("")
    forecast = await safe_get(f"/travel/trips/{trip_id}/forecast")
    return templates.TemplateResponse(request, "_travel_trip_weather.html", {"trip": trip, "forecast": forecast})


@router.get("/{trip_id}/cards/more", response_class=HTMLResponse)
async def trip_more_cards(trip_id: int, request: Request):
    all_visits = request.query_params.get("all_visits") in ("1", "true")
    trip = await safe_get(f"/travel/trips/{trip_id}", params={"all_visits": "true"} if all_visits else None)
    if trip is None:
        return HTMLResponse("")
    while_away = await safe_get(f"/travel/trips/{trip_id}/while-away")
    unlinked = await safe_get(f"/travel/trips/{trip_id}/unlinked-transactions", default=[])
    tagged = await safe_get(f"/travel/trips/{trip_id}/tagged-transactions")
    web_links = await safe_get(f"/travel/trips/{trip_id}/links", default=[])
    # The trip's home city, then the cities it stayed in (passed-through ones get no group).
    home = (trip.get("home") or {}).get("city")
    stayed = [c["city"] for c in trip.get("cities", []) if c["role"] == "stayed"]
    group_cities = ([home] if home else []) + [c for c in stayed if not home or c["id"] != home["id"]]
    return templates.TemplateResponse(request, "_travel_trip_more.html", {
        "trip": trip,
        "link_groups": await link_groups(group_cities, {link["url"] for link in web_links}),
        "while_away": while_away,
        "unlinked": unlinked or [],
        "tagged": tagged or {"transactions": [], "cost": None},
        "preview_size": _WARNING_PREVIEW,
    })


@router.get("/{trip_id}", response_class=HTMLResponse)
async def trip_page(trip_id: int, request: Request):
    return await _trip_page(trip_id, request, f"/travel/{trip_id}")


async def _trip_page(trip_id: int, request: Request, base: str):
    all_visits = request.query_params.get("all_visits") in ("1", "true")
    trip = await safe_get(f"/travel/trips/{trip_id}", params={"all_visits": "true"} if all_visits else None)
    if trip is None:
        return RedirectResponse("/travel", status_code=302)
    places = await safe_get("/travel/places", params={"limit": 500}, default=[])
    # During the trip the card starts from today: the days behind are on the full timeline.
    ahead = [i for i in trip["timeline"] if i["local"][:10] >= local_today().isoformat()] if trip["status"] == "ongoing" else []
    preview = (ahead or trip["timeline"])[:_TIMELINE_PREVIEW]
    costs = await safe_get(f"/travel/trips/{trip_id}/costs")
    other_events = await safe_get(f"/travel/trips/{trip_id}/other-events", default=[])
    notes = await safe_get("/organizer/notes", params={"limit": 200}, default=[])
    web_links = await safe_get(f"/travel/trips/{trip_id}/links", default=[])
    checklist_note = (
        await safe_get(f"/organizer/notes/{trip['checklist_note_id']}") if trip.get("checklist_note_id") else None
    )
    entity_costs = {
        kind: {item["id"]: item for item in (costs or {}).get(kind, [])} for kind in ("legs", "stays", "visits")
    }
    visit_days: dict[str | None, list] = {}
    for visit in trip["visits"]:
        visit_days.setdefault(visit["visit_date"], []).append(visit)
    # Undated visits have no order of their own: keep each city's together.
    if None in visit_days:
        visit_days[None].sort(key=lambda v: v["place"]["city"]["name"])
    tags, finance_tags = await asyncio.gather(
        safe_get("/travel/tags", default=[]), safe_get("/finance/tags", default=[]),
    )
    return templates.TemplateResponse(request, "travel_trip.html", {
        "trip": trip, "base": base,
        "all_tags": [t["name"] for t in tags or []],
        "finance_tags": [t["name"] for t in finance_tags or []],
        "web_links": web_links, "link_kinds": LINK_KINDS, "links_preview": LINKS_PREVIEW,
        "empty_days": _empty_days(trip),
        "days": _group_by_day(preview),
        "today": local_today().isoformat(),
        "when": _trip_when(trip),
        "timeline_shown": len(preview),
        "timeline_total": len(trip["timeline"]),
        "visit_days": visit_days,
        "costs": costs,
        "other_events": other_events or [],
        "warning_groups": _warning_groups(trip["warnings"]),
        "preview_size": _WARNING_PREVIEW,
        "notes": notes or [],
        "checklist_note": checklist_note,
        "entity_costs": entity_costs,
        "all_visits": all_visits,
        "places": places,
        "place_kinds": _PLACE_KINDS,
        "leg_modes": _LEG_MODES,
        "traveler_needs": _TRAVELER_NEEDS,
        "zones": _ZONES,
        "default_zone": get_settings().timezone,
    })
