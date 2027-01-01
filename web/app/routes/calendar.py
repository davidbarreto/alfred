import calendar as cal_lib
import logging
from datetime import date, datetime, timedelta
from typing import Annotated
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import app.client as api
from app.config import get_settings
from app.shared.forward import error_detail, safe_get
from app.shared.google_auth import google_reauth_url
from app.shared.location_kinds import EVERYDAY_PICK_KINDS
from app.templates_config import templates
from app.shared.timezone import local_today

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/calendar")

_SYNC_TIMEOUT = 55.0  # the backend pulls the whole range from Google first; stays under nginx's 60 s proxy timeout


def _app_timezone() -> str:
    return get_settings().timezone


def _viewer_timezone(request: Request) -> str:
    return request.session.get("calendar_tz", _app_timezone())


def _as_aware(value: str, default_zone: ZoneInfo) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=default_zone)


def _event_zone(name: str | None, fallback: ZoneInfo) -> ZoneInfo:
    try:
        return ZoneInfo(name) if name else fallback
    except (KeyError, ValueError):
        return fallback


def _add_display_times(events: list[dict], viewer_tz: str) -> None:
    viewer_zone = ZoneInfo(viewer_tz)
    for ev in events:
        if ev["all_day"]:
            ev["display_start"] = ev["start_datetime"]
            ev["display_end"] = ev["end_datetime"]
            continue
        # The backend always normalizes start/end to its configured local timezone
        # before storing, regardless of the event's own origin timezone -- ev["timezone"]
        # is metadata about where the event came from, not the zone the returned
        # datetime is expressed in. The API sends an explicit offset; a naive value
        # (older payloads) is read as app-local time.
        app_zone = ZoneInfo(_app_timezone())
        start = _as_aware(ev["start_datetime"], app_zone)
        end = _as_aware(ev["end_datetime"], app_zone)
        ev["display_start"] = start.astimezone(viewer_zone).isoformat()
        ev["display_end"] = end.astimezone(viewer_zone).isoformat()
        # The edit form posts these wall times together with ev["timezone"], and the
        # provider reads them as wall time in that zone, so express them in that zone.
        form_start = start.astimezone(_event_zone(ev.get("timezone"), app_zone))
        form_end = end.astimezone(_event_zone(ev.get("timezone"), app_zone))
        ev["form_start_date"] = form_start.date().isoformat()
        ev["form_start_time"] = form_start.strftime("%H:%M")
        ev["form_end_time"] = form_end.strftime("%H:%M")


@router.get("/timezone", response_class=RedirectResponse)
async def set_viewer_timezone(request: Request, tz: str, year: int | None = None, month: int | None = None):
    request.session["calendar_tz"] = tz
    target = "/calendar/"
    if year is not None and month is not None:
        target += f"?year={year}&month={month}"
    return RedirectResponse(target, status_code=303)


def _month_range(year: int, month: int) -> tuple[str, str]:
    # Padded by a day on each side: converting to the viewer's timezone can shift an
    # event onto an adjacent calendar day, so the raw fetch window (in the app's local
    # timezone) must be wider than the displayed month to avoid missing it.
    first = date(year, month, 1) - timedelta(days=1)
    last_day = cal_lib.monthrange(year, month)[1]
    last = date(year, month, last_day) + timedelta(days=1)
    return (
        datetime(first.year, first.month, first.day).isoformat(),
        datetime(last.year, last.month, last.day, 23, 59, 59).isoformat(),
    )


async def _event_routines() -> list[dict]:
    """Active routines that can be attached to an event (those without their own schedule)."""
    try:
        routines = await api.get("/organizer/routines", params={"active": "true"})
    except httpx.HTTPError:
        return []
    return [r for r in routines if not r.get("recurrence_rule")]


async def _locations() -> list[dict]:
    """Every location for the event form's picker: active ones first, archived ones after (an event may sit there)."""
    locations = await safe_get("/organizer/places", default=[]) or []
    return sorted(locations, key=lambda loc: (not loc.get("active", True), loc.get("kind") != "home", loc.get("name", "")))


async def _holidays_by_date(start: date, end: date) -> dict[str, list[str]]:
    """Names of the primary calendar's public holidays per ISO date; none when the backend can't say."""
    holidays = await safe_get("/organizer/holidays", params={"from": start.isoformat(), "to": end.isoformat()}, default=[])
    by_date: dict[str, list[str]] = {}
    for holiday in holidays or []:
        if holiday.get("date") and holiday.get("name"):
            by_date.setdefault(holiday["date"], []).append(holiday["name"])
    return by_date


def suggest_location_id(event: dict, locations: list[dict]) -> int | None:
    """For an event with no location yet: the active location whose name or address equals its calendar location text."""
    if event.get("place_id") is not None:
        return None
    text = " ".join((event.get("location") or "").split()).lower()
    if not text:
        return None
    for loc in locations:
        if not loc.get("active", True):
            continue
        candidates = (loc.get("name"), loc.get("address"))
        if any(c and " ".join(c.split()).lower() == text for c in candidates):
            return loc.get("id")
    return None


@router.get("/", response_class=HTMLResponse)
async def calendar_page(request: Request):
    today = local_today()
    year = int(request.query_params.get("year", today.year))
    month = int(request.query_params.get("month", today.month))
    start, end = _month_range(year, month)

    api_error: str | None = None
    try:
        events = await api.get("/organizer/calendar-events", params={
            "start_from": start,
            "start_to": end,
            "limit": 200,
        })
    except httpx.HTTPStatusError as e:
        events = []
        api_error = f"API error {e.response.status_code}: {e.response.text[:200]}"
    except httpx.HTTPError as e:
        events = []
        api_error = f"Cannot reach backend: {e}"

    viewer_tz = _viewer_timezone(request)
    _add_display_times(events, viewer_tz)

    weeks = cal_lib.monthcalendar(year, month)
    month_name = date(year, month, 1).strftime("%B %Y")

    # Group events by date string (in the viewer's timezone) for quick lookup in template.
    # All-day events span every day between display_start and display_end (inclusive), so
    # they need to be bucketed under each of those dates, not just the start date.
    events_by_date: dict[str, list] = {}
    for ev in events:
        if ev["all_day"]:
            d = date.fromisoformat(ev["display_start"][:10])
            end_d = date.fromisoformat(ev["display_end"][:10])
            while d <= end_d:
                events_by_date.setdefault(d.isoformat(), []).append(ev)
                d += timedelta(days=1)
        else:
            ev_date = ev["display_start"][:10]
            events_by_date.setdefault(ev_date, []).append(ev)
    for day_events in events_by_date.values():
        day_events.sort(key=lambda e: (not e["all_day"], e["display_start"]))

    prev_month = month - 1 if month > 1 else 12
    prev_year = year if month > 1 else year - 1
    next_month = month + 1 if month < 12 else 1
    next_year = year if month < 12 else year + 1

    routines = await _event_routines()
    holidays = await _holidays_by_date(date(year, month, 1), date(year, month, cal_lib.monthrange(year, month)[1]))

    return templates.TemplateResponse(request, "calendar.html", {
        "api_error": api_error,
        "holidays_by_date": holidays,
        "routines": routines,
        "locations": await _locations(),
        "location_kinds": EVERYDAY_PICK_KINDS,
        "known_tags": await safe_get("/organizer/calendar-events/tags", default=[]),
        "events": events,
        "events_by_date": events_by_date,
        "weeks": weeks,
        "year": year,
        "month": month,
        "month_name": month_name,
        "today": today.isoformat(),
        "prev_year": prev_year,
        "prev_month": prev_month,
        "next_year": next_year,
        "next_month": next_month,
        "viewer_tz": viewer_tz,
        "app_tz": _app_timezone(),
        "google_reauth_url": await google_reauth_url("google-calendar"),
    })


@router.post("/sync")
async def sync_with_google(
    start: Annotated[str | None, Form()] = None,
    end: Annotated[str | None, Form()] = None,
):
    """Pull events from Google Calendar into Alfred; empty dates keep the backend defaults (today, 3 months on)."""
    params = {key: value.strip() for key, value in (("start", start), ("end", end)) if value and value.strip()}
    try:
        for value in params.values():
            date.fromisoformat(value)
    except ValueError:
        return HTMLResponse("Dates must be YYYY-MM-DD.", status_code=422)
    if "start" in params and "end" in params and params["end"] < params["start"]:
        return HTMLResponse("The end date must be on or after the start date.", status_code=422)
    path = "/integration/google-calendar/sync"
    if params:
        path += f"?{urlencode(params)}"
    try:
        result = await api.post(path, timeout=_SYNC_TIMEOUT)
    except httpx.HTTPStatusError as e:
        return HTMLResponse(_backend_detail(e, "Sync with Google Calendar failed."), status_code=422)
    except httpx.HTTPError:
        logger.warning("Calendar sync: backend unreachable or timed out")
        return HTMLResponse("Sync with Google Calendar failed.", status_code=422)
    return JSONResponse(result)


def _add_occurrence_dates(events: list[dict]) -> None:
    """Tag each recurring occurrence with the date its series has it on (`occurrence_date`) and whether it was moved.

    A moved occurrence is listed where it is now, but skip, move and end-series identify it by the original date.
    """
    for ev in events:
        if not ev.get("recurrence_rule"):
            continue
        original = next(
            (o["occurrence_date"] for o in ev.get("overrides", []) if o["start_datetime"] == ev["start_datetime"]), None
        )
        ev["occurrence_date"] = original or ev["start_datetime"][:10]
        ev["moved"] = original is not None


@router.get("/day/{date_str}", response_class=HTMLResponse)
async def calendar_day(date_str: str, request: Request):
    try:
        day = date.fromisoformat(date_str)
    except ValueError:
        return HTMLResponse('<p class="text-sm text-gray-400 p-4">Invalid date.</p>')

    # Padded by a day on each side for the same reason as _month_range: the raw fetch
    # window is in the app's local timezone, not the viewer's display timezone.
    fetch_start = datetime(day.year, day.month, day.day) - timedelta(days=1)
    fetch_end = datetime(day.year, day.month, day.day, 23, 59, 59) + timedelta(days=1)

    try:
        events = await api.get("/organizer/calendar-events", params={
            "start_from": fetch_start.isoformat(),
            "start_to": fetch_end.isoformat(),
            "limit": 200,
            # The day view says what time off silenced, so nothing disappears without a word.
            "include_time_off": "true",
        })
    except httpx.HTTPError:
        return HTMLResponse('<p class="text-sm text-gray-400 p-4">Could not load events.</p>')

    _add_display_times(events, _viewer_timezone(request))
    _add_occurrence_dates(events)
    locations = await _locations()
    for ev in events:
        ev["suggested_location_id"] = suggest_location_id(ev, locations)

    def _covers_day(ev: dict) -> bool:
        if ev["all_day"]:
            return ev["display_start"][:10] <= date_str <= ev["display_end"][:10]
        return ev["display_start"][:10] == date_str

    events = [e for e in events if _covers_day(e)]
    events.sort(key=lambda e: (not e["all_day"], e["display_start"]))
    silenced = [e for e in events if e.get("time_off")]
    events = [e for e in events if not e.get("time_off")]

    holidays = await _holidays_by_date(day, day)

    return templates.TemplateResponse(request, "_calendar_day.html", {
        "day": day,
        "day_str": date_str,
        "events": events,
        "silenced": silenced,
        "holidays": holidays.get(date_str, []),
    })


def _whole_number(raw: str | None, label: str) -> int:
    value = (raw or "").strip()
    if not value:
        return 0
    if not value.isdigit():
        raise ValueError(f"{label} must be a whole number.")
    return int(value)


def _event_payload(
    title: str, start_date: str, start_time: str, end_time: str, location: str, all_day: str,
    recurrence_rule: str | None = None, timezone: str | None = None, end_date: str | None = None,
    notification_profile: str | None = None,
    availability: str | None = None,
    presence: str | None = None,
    travel_minutes: str | None = None,
    routine_id: str | None = None,
    tags: str | None = None,
) -> dict:
    is_all_day = bool(all_day)
    if is_all_day:
        start_iso = f"{start_date}T00:00:00"
        end_iso = f"{end_date or start_date}T23:59:59"
    else:
        start_iso = f"{start_date}T{start_time}:00"
        end_iso = f"{start_date}T{end_time}:00"

    return {
        "title": title,
        "start_datetime": start_iso,
        "end_datetime": end_iso,
        "all_day": is_all_day,
        "location": location or None,
        "recurrence_rule": recurrence_rule or None,
        "timezone": timezone or None,
        "notification_profile": notification_profile or None,
        "availability": availability or None,
        "presence": presence or "in_person",
        "travel_minutes": _whole_number(travel_minutes, "Travel time"),
        "routine_id": _whole_number(routine_id, "Routine") if routine_id else None,
        "place_id": None,  # set by the route from the picker
        "tags": [t.strip() for t in (tags or "").split(",") if t.strip()],
    }


_NEW_LOCATION = "new"


def parse_minutes_by_mode(raw: str | None) -> list[tuple[str, int]]:
    """'metro=20, foot=35' as [(mode, minutes)]; empty means none."""
    pairs = []
    for part in filter(None, (p.strip() for p in (raw or "").replace(";", ",").split(","))):
        mode, equals, minutes = part.partition("=")
        mode = mode.strip().lower()
        if not equals or not mode or not minutes.strip().isdigit() or not 1 <= int(minutes) <= 600:
            raise ValueError(f"Minutes from Home: write mode=minutes, e.g. metro=20, foot=35 (got {part!r}).")
        pairs.append((mode, int(minutes)))
    return pairs


async def _event_location_id(choice: str | None, name: str | None, kind: str | None, from_home: str | None) -> int | None:
    """The picked location id; "new" first creates the location and its travel times from Home.

    Raises ValueError with a message for the form.
    """
    choice = (choice or "").strip()
    if not choice:
        return None
    if choice != _NEW_LOCATION:
        if not choice.isdigit():
            raise ValueError("Pick a location from the list.")
        return int(choice)
    name = (name or "").strip()
    if not name:
        raise ValueError("Give the new location a name.")
    routes = parse_minutes_by_mode(from_home)
    home = None
    if routes:
        homes = await api.get("/organizer/places", params={"kind": "home"})
        if not homes:
            raise ValueError("There is no Home place yet: add it on Places, or leave the minutes empty.")
        home = homes[0]["id"]
    created = await api.post("/organizer/places", json={"name": name, "kind": (kind or "").strip() or "other"})
    for mode, minutes in routes:
        await api.put(
            f"/organizer/places/{home}/travel-times",
            json={"destination_id": created["id"], "mode": mode, "minutes": minutes},
        )
    return created["id"]


async def _form_location_id(
    location_id: str | None, new_location_name: str | None, new_location_kind: str | None,
    new_location_from_home: str | None,
) -> int | None:
    try:
        return await _event_location_id(location_id, new_location_name, new_location_kind, new_location_from_home)
    except httpx.HTTPStatusError as e:
        raise ValueError(error_detail(e, "Could not create the location.")) from e


@router.post("/", response_class=HTMLResponse)
async def create_event(
    request: Request,
    title: Annotated[str, Form()],
    start_date: Annotated[str, Form()],
    start_time: Annotated[str, Form()] = "09:00",
    end_time: Annotated[str, Form()] = "10:00",
    location: Annotated[str, Form()] = "",
    all_day: Annotated[str, Form()] = "",
    recurrence_rule: Annotated[str | None, Form()] = None,
    timezone: Annotated[str | None, Form()] = None,
    end_date: Annotated[str | None, Form()] = None,
    notification_profile: Annotated[str | None, Form()] = None,
    availability: Annotated[str | None, Form()] = None,
    presence: Annotated[str | None, Form()] = None,
    travel_minutes: Annotated[str | None, Form()] = None,
    routine_id: Annotated[str | None, Form()] = None,
    tags: Annotated[str | None, Form()] = None,
    location_id: Annotated[str | None, Form()] = None,
    new_location_name: Annotated[str | None, Form()] = None,
    new_location_kind: Annotated[str | None, Form()] = None,
    new_location_from_home: Annotated[str | None, Form()] = None,
):
    try:
        payload = _event_payload(
            title, start_date, start_time, end_time, location, all_day,
            recurrence_rule, timezone, end_date, notification_profile,
            availability, presence, travel_minutes, routine_id, tags,
        )
        payload["place_id"] = await _form_location_id(
            location_id, new_location_name, new_location_kind, new_location_from_home,
        )
    except ValueError as exc:
        return HTMLResponse(str(exc), status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Could not create the location.", status_code=422)
    try:
        await api.post("/organizer/calendar-events", json=payload)
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", "Failed to create event.")
        except Exception:
            detail = "Failed to create event."
        return HTMLResponse(detail, status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to create event.", status_code=422)

    return HTMLResponse("", status_code=204)


@router.patch("/{event_id}", response_class=HTMLResponse)
async def update_event(
    event_id: int,
    request: Request,
    title: Annotated[str, Form()],
    start_date: Annotated[str, Form()],
    start_time: Annotated[str, Form()] = "09:00",
    end_time: Annotated[str, Form()] = "10:00",
    location: Annotated[str, Form()] = "",
    all_day: Annotated[str, Form()] = "",
    recurrence_rule: Annotated[str | None, Form()] = None,
    timezone: Annotated[str | None, Form()] = None,
    end_date: Annotated[str | None, Form()] = None,
    notification_profile: Annotated[str | None, Form()] = None,
    availability: Annotated[str | None, Form()] = None,
    presence: Annotated[str | None, Form()] = None,
    travel_minutes: Annotated[str | None, Form()] = None,
    routine_id: Annotated[str | None, Form()] = None,
    tags: Annotated[str | None, Form()] = None,
    location_id: Annotated[str | None, Form()] = None,
    new_location_name: Annotated[str | None, Form()] = None,
    new_location_kind: Annotated[str | None, Form()] = None,
    new_location_from_home: Annotated[str | None, Form()] = None,
):
    try:
        payload = _event_payload(
            title, start_date, start_time, end_time, location, all_day,
            recurrence_rule, timezone, end_date, notification_profile,
            availability, presence, travel_minutes, routine_id, tags,
        )
        payload["place_id"] = await _form_location_id(
            location_id, new_location_name, new_location_kind, new_location_from_home,
        )
    except ValueError as exc:
        return HTMLResponse(str(exc), status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Could not create the location.", status_code=422)
    try:
        await api.patch(f"/organizer/calendar-events/{event_id}", json=payload)
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", "Failed to update event.")
        except Exception:
            detail = "Failed to update event."
        return HTMLResponse(detail, status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to update event.", status_code=422)

    return HTMLResponse("", status_code=204)


def _backend_detail(exc: httpx.HTTPStatusError, fallback: str) -> str:
    try:
        detail = exc.response.json().get("detail")
    except Exception:
        return fallback
    return detail if isinstance(detail, str) else fallback


@router.post("/{event_id}/skip", response_class=HTMLResponse)
async def skip_occurrence(event_id: int, occurrence_date: Annotated[str, Form()]):
    try:
        await api.post(f"/organizer/calendar-events/{event_id}/skips", json={"occurrence_date": occurrence_date})
    except httpx.HTTPStatusError as e:
        return HTMLResponse(_backend_detail(e, "Failed to skip this occurrence."), status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to skip this occurrence.", status_code=422)
    return HTMLResponse("", status_code=204)


@router.delete("/{event_id}/skip/{occurrence_date}", response_class=HTMLResponse)
async def restore_occurrence(event_id: int, occurrence_date: str):
    try:
        await api.delete(f"/organizer/calendar-events/{event_id}/skips/{occurrence_date}")
    except httpx.HTTPStatusError as e:
        return HTMLResponse(_backend_detail(e, "Failed to restore this occurrence."), status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to restore this occurrence.", status_code=422)
    return HTMLResponse("", status_code=204)


@router.post("/{event_id}/move", response_class=HTMLResponse)
async def move_occurrence(
    event_id: int,
    occurrence_date: Annotated[str, Form()],
    start_datetime: Annotated[str, Form()],
    end_datetime: Annotated[str, Form()],
):
    body = {"occurrence_date": occurrence_date, "start_datetime": start_datetime, "end_datetime": end_datetime}
    try:
        await api.post(f"/organizer/calendar-events/{event_id}/overrides", json=body, timeout=30.0)
    except httpx.HTTPStatusError as e:
        return HTMLResponse(_backend_detail(e, "Failed to move this occurrence."), status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to move this occurrence.", status_code=422)
    return HTMLResponse("", status_code=204)


@router.delete("/{event_id}/move/{occurrence_date}", response_class=HTMLResponse)
async def put_occurrence_back(event_id: int, occurrence_date: str):
    try:
        await api.delete(f"/organizer/calendar-events/{event_id}/overrides/{occurrence_date}", timeout=30.0)
    except httpx.HTTPStatusError as e:
        return HTMLResponse(_backend_detail(e, "Failed to put this occurrence back."), status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to put this occurrence back.", status_code=422)
    return HTMLResponse("", status_code=204)


@router.post("/{event_id}/end-series", response_class=HTMLResponse)
async def end_series(event_id: int, from_date: Annotated[str, Form()]):
    try:
        await api.post(f"/organizer/calendar-events/{event_id}/end-series", json={"from_date": from_date}, timeout=30.0)
    except httpx.HTTPStatusError as e:
        return HTMLResponse(_backend_detail(e, "Failed to end the series."), status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to end the series.", status_code=422)
    return HTMLResponse("", status_code=204)


@router.delete("/{event_id}", response_class=HTMLResponse)
async def delete_event(event_id: int):
    try:
        await api.delete(f"/organizer/calendar-events/{event_id}")
    except httpx.HTTPStatusError as e:
        try:
            detail = e.response.json().get("detail", "Failed to delete event.")
        except Exception:
            detail = "Failed to delete event."
        return HTMLResponse(detail, status_code=422)
    except httpx.HTTPError:
        return HTMLResponse("Failed to delete event.", status_code=422)

    return HTMLResponse("", status_code=204)
