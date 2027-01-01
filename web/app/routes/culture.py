"""Culture (events advisor): shows, favourites and the Spotify connection (docs/modules/culture.md)."""
import asyncio
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import app.client as api
from app.shared.forward import forward, safe_get
from app.shared.timezone import local_today
from app.templates_config import templates

router = APIRouter(prefix="/culture")

_KINDS = ["artist", "band", "work", "composer", "company", "director", "actor", "venue", "genre", "song"]
_CATEGORIES = ["concert", "orchestra", "opera", "musical", "theatre", "cinema"]
_RATINGS = ["love", "like", "avoid"]
_STATES = {"confirmed": "Confirmed", "removed": "Removed"}
# The favourites page shows this many suggestions; the rest are on their own page.
_SUGGESTIONS_PREVIEW = 5
_PAGE_SIZE = 50
_ALL = 500
# An import pages through the whole Spotify library.
_IMPORT_TIMEOUT = 180.0


def _pagination(items: list, offset: int) -> tuple[list, bool, bool]:
    has_next = len(items) > _PAGE_SIZE
    return items[:_PAGE_SIZE], has_next, offset > 0


def _context(**extra) -> dict:
    return {"kinds": _KINDS, "categories": _CATEGORIES, "ratings": _RATINGS, **extra}


# What the overview shows of each list, and the full list behind "See all".
_PREVIEW = 5
_VIEWS: dict[str, tuple[str, dict]] = {
    "ask": ("Did you go?", {"outcome": "ask"}),
    "upcoming": ("Booked", {"outcome": "upcoming"}),
    "on_sale": ("On sale soon", {"status": "active", "on_sale_soon": True}),
    "interested": ("Interested", {"status": "interested", "past": False}),
    "new": ("New", {"status": "new", "past": False}),
    "attended": ("Attended", {"outcome": "attended", "newest_first": True}),
    "missed": ("Missed", {"outcome": "missed", "newest_first": True}),
    "booked": ("All bookings", {"status": "booked", "newest_first": True}),
    "dismissed": ("Dismissed", {"status": "dismissed", "newest_first": True}),
}
_OVERVIEW = ("ask", "upcoming", "on_sale", "interested", "new")
_HISTORY = ("attended", "missed", "booked", "dismissed")
_EVENT_ACTIONS = ("interested", "dismiss", "book", "attend", "miss")


@router.get("", response_class=HTMLResponse)
async def culture_home(request: Request):
    budget, *lists = await asyncio.gather(
        safe_get("/culture/budget"),
        *(safe_get("/culture/events", params={**_VIEWS[view][1], "limit": _ALL}) for view in _OVERVIEW),
    )
    sections = [
        {"view": view, "title": _VIEWS[view][0], "events": found[:_PREVIEW], "total": len(found)}
        for view, found in zip(_OVERVIEW, lists) if found
    ]
    return templates.TemplateResponse(request, "culture.html", {
        "sections": sections, "budget": budget, "available": any(found is not None for found in lists),
        "history": [(view, _VIEWS[view][0]) for view in _HISTORY],
    })


@router.get("/shows", response_class=HTMLResponse)
async def shows_page(request: Request, view: str = "upcoming", offset: int = 0):
    view = view if view in _VIEWS else "upcoming"
    offset = max(offset, 0)
    title, params = _VIEWS[view]
    found = await safe_get("/culture/events", params={**params, "limit": _PAGE_SIZE + 1, "offset": offset})
    items, has_next, has_prev = _pagination(found or [], offset)
    return templates.TemplateResponse(request, "culture_shows.html", {
        "title": title, "view": view, "events": items, "available": found is not None,
        "has_next": has_next, "has_prev": has_prev,
        "next_url": f"/culture/shows?view={view}&offset={offset + _PAGE_SIZE}",
        "prev_url": f"/culture/shows?view={view}&offset={max(offset - _PAGE_SIZE, 0)}",
    })


@router.get("/events/{event_id}", response_class=HTMLResponse)
async def event_page(request: Request, event_id: int):
    event = await safe_get(f"/culture/events/{event_id}")
    budget = None
    if event:
        budget = await safe_get(
            "/culture/budget", params={"year": (event["visit_date"] or event["starts_on"])[:4], "include_travel": True}
        )
    return templates.TemplateResponse(
        request, "culture_event.html", {"event": event, "budget": budget, "today": local_today().isoformat()},
        status_code=200 if event else 404
    )


@router.post("/events/{event_id}/{action}")
async def event_action(event_id: int, action: str, request: Request):
    if action not in _EVENT_ACTIONS:
        return JSONResponse({"error": "Unknown action."}, status_code=404)
    body = await request.json()
    return await forward(
        api.post(f"/culture/events/{event_id}/{action}", json=body), "Could not update the show."
    )


@router.get("/favourites", response_class=HTMLResponse)
async def favourites_page(
    request: Request, kind: str = "", rating: str = "", state: str = "confirmed", q: str = "", offset: int = 0,
):
    state = state if state in _STATES else "confirmed"
    offset = max(offset, 0)
    filters = {"kind": kind if kind in _KINDS else "", "rating": rating if rating in _RATINGS else "",
               "state": state, "q": q.strip()}
    params = {key: value for key, value in filters.items() if value}
    favourites, suggestions, spotify = await asyncio.gather(
        safe_get("/culture/favourites", params={**params, "limit": _PAGE_SIZE + 1, "offset": offset}),
        safe_get("/culture/favourites", params={"state": "suggested", "limit": _ALL}, default=[]),
        safe_get("/integration/spotify/status"),
    )
    items, has_next, has_prev = _pagination(favourites or [], offset)
    return templates.TemplateResponse(request, "culture_favourites.html", _context(
        favourites=items, available=favourites is not None, filters=filters, states=_STATES,
        suggestions=suggestions[:_SUGGESTIONS_PREVIEW], suggestions_total=len(suggestions), spotify=spotify,
        has_next=has_next, has_prev=has_prev,
        next_url=f"/culture/favourites?{urlencode({**params, 'offset': offset + _PAGE_SIZE})}",
        prev_url=f"/culture/favourites?{urlencode({**params, 'offset': max(offset - _PAGE_SIZE, 0)})}",
    ))


@router.get("/favourites/suggestions", response_class=HTMLResponse)
async def suggestions_page(request: Request, offset: int = 0):
    offset = max(offset, 0)
    found = await safe_get(
        "/culture/favourites", params={"state": "suggested", "limit": _PAGE_SIZE + 1, "offset": offset}
    )
    items, has_next, has_prev = _pagination(found or [], offset)
    return templates.TemplateResponse(request, "culture_suggestions.html", _context(
        favourites=items, available=found is not None, has_next=has_next, has_prev=has_prev,
        next_url=f"/culture/favourites/suggestions?offset={offset + _PAGE_SIZE}",
        prev_url=f"/culture/favourites/suggestions?offset={max(offset - _PAGE_SIZE, 0)}",
    ))


@router.post("/favourites")
async def add_favourite(request: Request):
    return await forward(api.post("/culture/favourites", json=await request.json()), "Could not add the favourite.")


@router.patch("/favourites/{favourite_id}")
async def update_favourite(favourite_id: int, request: Request):
    body = await request.json()
    return await forward(api.patch(f"/culture/favourites/{favourite_id}", json=body), "Could not update the favourite.")


@router.delete("/favourites/{favourite_id}")
async def remove_favourite(favourite_id: int):
    # Removing is a state, so the row stays and imports leave it alone.
    return await forward(
        api.patch(f"/culture/favourites/{favourite_id}", json={"state": "removed"}), "Could not remove the favourite."
    )


@router.get("/spotify/connect")
async def connect_spotify():
    found = await safe_get("/integration/spotify/oauth/url")
    return RedirectResponse(found["url"] if found else "/culture/favourites", status_code=302)


@router.post("/spotify/import")
async def import_spotify():
    return await forward(api.post("/culture/import/spotify", timeout=_IMPORT_TIMEOUT), "The import failed.")


@router.delete("/spotify")
async def disconnect_spotify():
    # api.delete drops the backend's count; the page only needs to reload.
    async def call() -> dict:
        await api.delete("/integration/spotify")
        return {}

    return await forward(call(), "Could not disconnect Spotify.")
