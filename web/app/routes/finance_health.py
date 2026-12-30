"""The financial checkup: the score, warnings and tips page, the snapshot history and the save button's write."""
import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

import app.client as api
from app.shared.forward import forward, safe_get
from app.templates_config import templates

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/finance")

_HISTORY_PREVIEW = 5
_HISTORY_MAX = 100


@router.get("/health", response_class=HTMLResponse)
async def health_page(request: Request):
    """The checkup computed now, with the latest snapshots (the first 5; the rest on their own page)."""
    health, projection = await asyncio.gather(safe_get("/finance/health"), safe_get("/finance/projection"))
    snapshots = await safe_get("/finance/health/snapshots", {"limit": _HISTORY_PREVIEW + 1}, default=[])
    snapshots = snapshots or []
    return templates.TemplateResponse(request, "finance_health.html", {
        "health": health, "load_failed": health is None, "projection": projection,
        "snapshots": snapshots[:_HISTORY_PREVIEW], "more_snapshots": len(snapshots) > _HISTORY_PREVIEW,
    })


@router.get("/health/card", response_class=HTMLResponse)
async def health_card(request: Request):
    """The finance page's banner and checkup card, loaded after the page: the checkup is its slowest call."""
    return templates.TemplateResponse(request, "_finance_health_card.html", {"health": await safe_get("/finance/health")})


@router.get("/health/history", response_class=HTMLResponse)
async def health_history_page(request: Request):
    snapshots = await safe_get("/finance/health/snapshots", {"limit": _HISTORY_MAX})
    return templates.TemplateResponse(request, "finance_health_history.html", {
        "snapshots": snapshots or [], "load_failed": snapshots is None,
    })


@router.post("/health/snapshots")
async def save_snapshot(request: Request):
    return await forward(api.post("/finance/health/snapshots", json=await request.json()), "Could not save the checkup.")
