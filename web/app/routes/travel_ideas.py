"""Trip ideas: trips not yet booked, with the prices seen for them (docs/modules/travel.md, *Trip ideas*)."""
import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import app.client as api
from app.shared.forward import forward, safe_get
from app.shared.link_groups import LINK_KINDS, LINKS_PREVIEW
from app.templates_config import templates

router = APIRouter(prefix="/travel/ideas")

# The travel page shows this many ideas; the rest are on /travel/ideas. Prices and links are capped the same way.
IDEAS_PREVIEW = 5
_PRICES_PREVIEW = 5
_STATUSES = {"active": "Open ideas", "idea": "Ideas", "shortlisted": "Shortlisted", "booked": "Booked", "dropped": "Dropped", "all": "All"}
_STRATEGIES = {
    "plan": "Plan", "price_target": "Price target", "budget_first": "Budget first", "below_normal": "Below normal price",
}
_SEASONS = ["winter", "spring", "summer", "autumn"]
_PRICE_SOURCES = ["google_flights_alert", "booking", "web", "user", "travelpayouts"]
_ALL = 500


async def _city_ids(text: str) -> list[int] | JSONResponse:
    """City names or ids typed as a comma-separated list; a name must match exactly one city."""
    ids: list[int] = []
    for ref in (part.strip() for part in text.split(",")):
        if not ref:
            continue
        if ref.isdigit():
            ids.append(int(ref))
            continue
        found = await safe_get("/location/cities", params={"q": ref})
        matches = [c for c in found or [] if c["name"].lower() == ref.lower()]
        if len(matches) != 1:
            reason = "no city" if not matches else "several cities"
            return JSONResponse({"error": f"{ref}: {reason} with that name. Use the city's id or add the city first."}, status_code=400)
        ids.append(matches[0]["id"])
    return ids


async def _body_with_cities(request: Request) -> dict | JSONResponse:
    body = await request.json()
    if isinstance(body.get("cities"), str):
        ids = await _city_ids(body.pop("cities"))
        if isinstance(ids, JSONResponse):
            return ids
        body["city_ids"] = ids
    return body


@router.get("", response_class=HTMLResponse)
async def ideas_page(request: Request, status: str = "active", city: int | None = None):
    status = status if status in _STATUSES else "active"
    params: dict = {"status": status, "limit": _ALL}
    if city:
        params["city"] = city
    ideas = await safe_get("/travel/ideas", params=params)
    tags = await safe_get("/travel/tags", default=[])
    return templates.TemplateResponse(request, "travel_ideas.html", {
        "ideas": ideas or [], "available": ideas is not None, "status": status, "statuses": _STATUSES, "city": city,
        "strategies": _STRATEGIES, "seasons": _SEASONS, "all_tags": [t["name"] for t in tags or []],
    })


@router.post("")
async def create_idea(request: Request):
    body = await _body_with_cities(request)
    if isinstance(body, JSONResponse):
        return body
    return await forward(api.post("/travel/ideas", json=body), "Could not add the idea.")


@router.get("/{idea_id}", response_class=HTMLResponse)
async def idea_page(request: Request, idea_id: int):
    idea, links, tags = await asyncio.gather(
        safe_get(f"/travel/ideas/{idea_id}"), safe_get(f"/travel/ideas/{idea_id}/links", default=[]),
        safe_get("/travel/tags", default=[]),
    )
    if idea is None:
        return templates.TemplateResponse(request, "travel_idea.html", {"idea": None}, status_code=404)
    prices = list(reversed(idea["prices"]))
    return templates.TemplateResponse(request, "travel_idea.html", {
        "idea": idea, "prices": prices[:_PRICES_PREVIEW], "prices_total": len(prices),
        "web_links": links or [], "link_kinds": LINK_KINDS, "links_preview": LINKS_PREVIEW,
        "links_url": f"/travel/ideas/{idea_id}/links", "owner_kind": "idea", "owner_id": idea_id,
        "strategies": _STRATEGIES, "seasons": _SEASONS, "price_sources": _PRICE_SOURCES,
        "all_tags": [t["name"] for t in tags or []],
        "city_text": ", ".join(c["name"] for c in idea["cities"]),
    })


@router.get("/{idea_id}/prices", response_class=HTMLResponse)
async def idea_prices_page(request: Request, idea_id: int):
    idea = await safe_get(f"/travel/ideas/{idea_id}")
    if idea is None:
        return RedirectResponse("/travel/ideas", status_code=302)
    return templates.TemplateResponse(request, "travel_idea_prices.html", {"idea": idea, "prices": list(reversed(idea["prices"]))})


@router.get("/{idea_id}/links", response_class=HTMLResponse)
async def idea_links_page(request: Request, idea_id: int):
    idea = await safe_get(f"/travel/ideas/{idea_id}")
    if idea is None:
        return RedirectResponse("/travel/ideas", status_code=302)
    links = await safe_get(f"/travel/ideas/{idea_id}/links", default=[])
    return templates.TemplateResponse(request, "travel_links.html", {
        "owner_kind": "idea", "owner_id": idea_id, "owner_name": idea["title"], "back_url": f"/travel/ideas/{idea_id}",
        "web_links": links, "link_kinds": LINK_KINDS,
    })


@router.patch("/{idea_id}")
async def update_idea(idea_id: int, request: Request):
    body = await _body_with_cities(request)
    if isinstance(body, JSONResponse):
        return body
    return await forward(api.patch(f"/travel/ideas/{idea_id}", json=body), "Could not update the idea.")


@router.delete("/{idea_id}")
async def delete_idea(idea_id: int):
    return await forward(api.delete(f"/travel/ideas/{idea_id}"), "Could not delete the idea.")


@router.post("/{idea_id}/book")
async def book_idea(idea_id: int, request: Request):
    return await forward(api.post(f"/travel/ideas/{idea_id}/book", json=await request.json()), "Could not book the idea.")


@router.post("/{idea_id}/prices")
async def add_price(idea_id: int, request: Request):
    return await forward(api.post(f"/travel/ideas/{idea_id}/prices", json=await request.json()), "Could not log the price.")


@router.delete("/{idea_id}/prices/{price_id}")
async def delete_price(idea_id: int, price_id: int):
    return await forward(api.delete(f"/travel/ideas/{idea_id}/prices/{price_id}"), "Could not delete the price.")


@router.post("/{idea_id}/links")
async def create_idea_link(idea_id: int, request: Request):
    return await forward(api.post(f"/travel/ideas/{idea_id}/links", json=await request.json()), "Could not add the link.")
