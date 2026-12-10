from datetime import date
from urllib.parse import urlencode

import re

import httpx
from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response

import app.client as api
from app.shared.forward import forward, safe_get
from app.templates_config import templates

router = APIRouter(prefix="/study")

_HISTORY_PAGE_SIZE = 10
_PLAN_ACTIONS = ("activate", "complete", "abandon")
_ITEM_ACTIONS = ("skip", "retire", "objective-reached")

_PRIORITY_COLOR = {
    "high": "text-red-600 bg-red-50",
    "medium": "text-amber-600 bg-amber-50",
    "low": "text-gray-500 bg-gray-50",
}
_STATUS_COLOR = {
    "completed": "text-green-600 bg-green-50",
    "abandoned": "text-gray-500 bg-gray-50",
}


def _pagination(items: list, offset: int) -> tuple[list, bool, bool]:
    has_next = len(items) > _HISTORY_PAGE_SIZE
    return items[:_HISTORY_PAGE_SIZE], has_next, offset > 0


def _error_detail(exc: httpx.HTTPStatusError, fallback: str) -> str:
    try:
        detail = exc.response.json().get("detail")
    except ValueError:
        return fallback
    return detail if isinstance(detail, str) else fallback


_CADENCES = {
    "Every day": "FREQ=DAILY",
    "Mon, Wed, Fri": "FREQ=WEEKLY;BYDAY=MO,WE,FR",
    "Tue and Thu": "FREQ=WEEKLY;BYDAY=TU,TH",
    "Once a week": "FREQ=WEEKLY",
}
_CADENCE_LABELS = {rule: label for label, rule in _CADENCES.items()}
_KIND_LABEL = {"one_shot": "one-off", "drill": "drill", "maintenance": "maintenance"}
_LOG_PAGE_SIZE = 25


@router.get("", response_class=HTMLResponse)
async def study_page(request: Request):
    try:
        overview = await api.get("/study/plans/overview")
    except httpx.HTTPError:
        overview = None
    today = await safe_get("/study/today")
    tracks = await safe_get("/study/tracks", default=[])
    return templates.TemplateResponse(request, "study.html", {
        "overview": overview,
        "today": today,
        "tracks": tracks or [],
        "priority_color": _PRIORITY_COLOR,
        "cadences": _CADENCES,
        "cadence_labels": _CADENCE_LABELS,
        "kind_label": _KIND_LABEL,
    })


_FENCED = re.compile(r"^```[ \t]*\w*[ \t]*\n.*?^```[ \t]*$", re.MULTILINE | re.DOTALL)


def _material_text(material: str | None) -> str:
    """An item's notes without its fenced notation blocks (the score shows those)."""
    return _FENCED.sub("", material or "").strip()


@router.get("/session", response_class=HTMLResponse)
async def session_page(request: Request):
    """The practice page: today's mixed session, or one track's session (`?track=<id>`, sized to its daily slot),
    with each item's score player or a metronome and one-tap logging."""
    params = request.query_params
    track_id = int(params["track"]) if params.get("track", "").isdigit() else None
    plan_id = int(params["plan"]) if params.get("plan", "").isdigit() else None
    focus_id = int(params["item"]) if params.get("item", "").isdigit() else None
    today = await safe_get("/study/today", params={"track_id": track_id} if track_id else None)
    if today is None and track_id is not None:
        raise HTTPException(status_code=404, detail="Not an active study track")
    plan = None
    if plan_id is not None:
        try:
            plan = await api.get(f"/study/plans/{plan_id}")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise HTTPException(status_code=404, detail="Study plan not found") from exc
            raise
        tracks = await safe_get("/study/tracks", default=[]) or []
        items = _plan_practice_items(plan, tracks, focus_id)
    else:
        items = (today or {}).get("items", [])
    items = [item | {"notes": _material_text(item.get("material"))} for item in items]
    tabs = [t for t in (today or {}).get("budget", {}).get("tracks", []) if not t.get("paused")]
    return templates.TemplateResponse(request, "study_session.html", {
        "today": today, "track_id": None if plan else track_id, "tabs": tabs, "plan": plan, "focus_id": focus_id,
        "session_items": [i for i in items if not i.get("extra")], "extra_items": [i for i in items if i.get("extra")],
        "kind_label": _KIND_LABEL,
    })


_ROLE_ORDER = {"warmup": 0, "exercise": 1, None: 1, "application": 2}


def _path_steps(units: list[dict], items: list[dict]) -> list[dict]:
    """A path's units as steps, each with everything practised in it: the path-wide items (stored once, active in
    every unit, flagged `every_step`) and the unit's own, in session order (warm-up, exercises, application)."""
    path_wide = [item | {"every_step": True} for item in items if item.get("unit_id") is None]
    steps = []
    for unit in units:
        own = [item for item in items if item.get("unit_id") == unit["id"]]
        step_items = sorted(path_wide + own, key=lambda item: _ROLE_ORDER.get(item.get("role"), 1))
        steps.append({"unit": unit, "items": step_items})
    return steps


def _plan_practice_items(plan: dict, tracks: list[dict], focus_id: int | None) -> list[dict]:
    """A plan's items shaped as session items: its path-wide items and current unit's (every open item for a plan
    without units), plus the focused item wherever it sits. Retired and finished items are left out."""
    track_name = next((t["name"] for t in tracks if t["id"] == plan["track_id"]), "")
    units = {unit["id"]: unit for unit in plan.get("units") or []}

    def practisable(item: dict) -> bool:
        if item["id"] == focus_id:
            return True
        if item.get("done") or item.get("retired_at"):
            return False
        unit = units.get(item.get("unit_id"))
        return unit is None or unit["status"] == "current"

    result = []
    for item in plan["items"]:
        if not practisable(item):
            continue
        unit = units.get(item.get("unit_id")) or {}
        result.append({
            "item_id": item["id"], "plan_id": plan["id"], "plan_title": plan["title"], "track_id": plan["track_id"],
            "track_name": track_name, "description": item["description"], "url": item.get("url"), "kind": item["kind"],
            "role": item.get("role"), "minutes": item["minutes"], "objective": item.get("objective"),
            "target": item.get("target"), "target_unit": item.get("target_unit"), "material": item.get("material"),
            "score": item.get("score"), "unit_title": unit.get("title"), "unit_concept": unit.get("concept"),
        })
    return result


def _log_filters(request: Request) -> dict[str, str]:
    """The practice log's filters from the query string: `track` (an id) and `since` (YYYY-MM-DD); bad values drop."""
    filters = {}
    if (track := request.query_params.get("track", "")).isdigit():
        filters["track"] = track
    since = request.query_params.get("since", "")
    try:
        filters["since"] = date.fromisoformat(since).isoformat()
    except ValueError:
        pass
    return filters


@router.get("/log", response_class=HTMLResponse)
async def log_page(request: Request):
    """Every practice log, newest first; with a track and a "since" date it is the teacher view: what was practised
    in the period with each item's first and last value."""
    offset = max(0, int(request.query_params.get("offset", "0")))
    filters = _log_filters(request)
    params: dict = {"limit": _LOG_PAGE_SIZE + 1, "offset": offset}
    if "track" in filters:
        params["track_id"] = int(filters["track"])
    if "since" in filters:
        params["since"] = filters["since"]
    raw = await safe_get("/study/logs", params=params, default=[])
    logs, has_next, has_prev = _log_pagination(raw or [], offset)
    progress = None
    if "since" in filters:
        progress_params = {k: v for k, v in params.items() if k in ("since", "track_id")}
        progress = await safe_get("/study/logs/progress", params=progress_params, default=[])
    tracks = await safe_get("/study/tracks", default=[])
    return templates.TemplateResponse(request, "study_log.html", {
        "logs": logs, "offset": offset, "page_size": _LOG_PAGE_SIZE, "has_next": has_next, "has_prev": has_prev,
        "filters": filters, "filter_query": urlencode(filters), "progress": progress, "tracks": tracks or [],
    })


_INSIGHT_WEEKS = 12


@router.get("/insights", response_class=HTMLResponse)
async def insights_page(request: Request):
    """Minutes practised per track per week against its share (a dashed line): the share is a guide, and this shows
    how often a track runs over it."""
    history = await safe_get("/study/budget/history", params={"weeks": _INSIGHT_WEEKS})
    labels = [f"{date.fromisoformat(week).day} {date.fromisoformat(week):%b}" for week in (history or {}).get("weeks", [])]
    return templates.TemplateResponse(request, "study_insights.html", {
        "tracks": (history or {}).get("tracks", []), "labels": labels, "weeks": _INSIGHT_WEEKS,
        "unavailable": history is None,
    })


@router.get("/plans/{plan_id}", response_class=HTMLResponse)
async def plan_page(request: Request, plan_id: int):
    try:
        plan = await api.get(f"/study/plans/{plan_id}")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(status_code=404, detail="Study plan not found") from exc
        raise
    tracks = await safe_get("/study/tracks", default=[])
    units = plan.get("units") or []
    return templates.TemplateResponse(request, "study_plan.html", {
        "plan": plan, "tracks": tracks or [], "cadences": _CADENCES, "cadence_labels": _CADENCE_LABELS,
        "kind_label": _KIND_LABEL, "steps": _path_steps(units, plan["items"]),
        "current_step": next((n for n, unit in enumerate(units, 1) if unit["status"] == "current"), None),
        "items_by_id": {
            item["id"]: {k: item.get(k) for k in ("id", "description", "material", "score")} for item in plan["items"]
        },
    })


def _log_pagination(items: list, offset: int) -> tuple[list, bool, bool]:
    return items[:_LOG_PAGE_SIZE], len(items) > _LOG_PAGE_SIZE, offset > 0


@router.get("/history-section", response_class=HTMLResponse)
async def history_section(request: Request):
    offset = max(0, int(request.query_params.get("offset", "0")))
    try:
        raw = await api.get("/study/plans", params={"closed": "true", "limit": _HISTORY_PAGE_SIZE + 1, "offset": offset})
    except httpx.HTTPError:
        raw = []
    plans, has_next, has_prev = _pagination(raw or [], offset)
    return templates.TemplateResponse(request, "_study_history.html", {
        "plans": plans,
        "history_offset": offset,
        "history_has_next": has_next,
        "history_has_prev": has_prev,
        "status_color": _STATUS_COLOR,
    })


@router.post("/plans/generate")
async def generate_plan():
    try:
        plan = await api.post("/study/plans/generate", timeout=60.0)
    except httpx.HTTPStatusError as exc:
        return JSONResponse({"error": _error_detail(exc, "Could not generate a study plan.")}, status_code=502)
    except httpx.HTTPError:
        return JSONResponse({"error": "Could not generate a study plan."}, status_code=502)
    return JSONResponse(plan)


@router.post("/plans/{plan_id}/items")
async def add_item(plan_id: int, request: Request):
    return await forward(
        api.post(f"/study/plans/{plan_id}/items", json=await request.json()), "Could not add the item."
    )


@router.post("/plans/{plan_id}/{action}")
async def plan_action(plan_id: int, action: str):
    if action not in _PLAN_ACTIONS:
        return JSONResponse({"error": "Unknown action."}, status_code=404)
    try:
        plan = await api.post(f"/study/plans/{plan_id}/{action}")
    except httpx.HTTPStatusError as exc:
        return JSONResponse(
            {"error": _error_detail(exc, "Could not update the plan.")}, status_code=exc.response.status_code
        )
    except httpx.HTTPError:
        return JSONResponse({"error": "Could not update the plan."}, status_code=502)
    return JSONResponse(plan)


@router.delete("/plans/{plan_id}")
async def delete_plan(plan_id: int):
    try:
        await api.delete(f"/study/plans/{plan_id}")
    except httpx.HTTPError:
        return JSONResponse({"error": "Could not delete the plan."}, status_code=502)
    return JSONResponse({"ok": True})


@router.post("/plans")
async def add_plan(request: Request):
    return await forward(api.post("/study/plans", json=await request.json()), "Could not add the plan.")


@router.post("/items/{item_id}/log")
async def log_item(item_id: int, request: Request):
    return await forward(api.post(f"/study/items/{item_id}/log", json=await request.json()), "Could not log it.")


@router.patch("/items/{item_id}")
async def update_item(item_id: int, request: Request):
    return await forward(api.patch(f"/study/items/{item_id}", json=await request.json()), "Could not save the item.")


@router.get("/items/{item_id}/score")
async def get_score(item_id: int):
    """The item's score passed through with its X-Score-Format header (the score view picks the reader by it)."""
    try:
        resp = await api.get_raw(f"/study/items/{item_id}/score")
    except httpx.HTTPStatusError as exc:
        return JSONResponse({"error": _error_detail(exc, "No score.")}, status_code=exc.response.status_code)
    except httpx.HTTPError:
        return JSONResponse({"error": "Could not load the score."}, status_code=502)
    return Response(
        content=resp.content, media_type=resp.headers.get("content-type", "application/octet-stream"),
        headers={"X-Score-Format": resp.headers.get("x-score-format", ""), "Cache-Control": "private, no-cache"},
    )


@router.put("/items/{item_id}/score")
async def set_score(item_id: int, file: UploadFile):
    data = await file.read()
    files = {"file": (file.filename or "score", data, file.content_type or "application/octet-stream")}
    return await forward(api.put_multipart(f"/study/items/{item_id}/score", files=files), "Could not upload the score.")


@router.delete("/items/{item_id}/score")
async def remove_score(item_id: int):
    try:
        await api.delete(f"/study/items/{item_id}/score")
    except httpx.HTTPStatusError as exc:
        return JSONResponse(
            {"error": _error_detail(exc, "Could not remove the score.")}, status_code=exc.response.status_code
        )
    except httpx.HTTPError:
        return JSONResponse({"error": "Could not remove the score."}, status_code=502)
    return JSONResponse({"ok": True})


@router.post("/units/{unit_id}/reached")
async def unit_reached(unit_id: int):
    return await forward(api.post(f"/study/units/{unit_id}/reached"), "Could not mark the unit reached.")


@router.post("/items/{item_id}/{action}")
async def item_action(item_id: int, action: str):
    if action not in _ITEM_ACTIONS:
        return JSONResponse({"error": "Unknown action."}, status_code=404)
    return await forward(api.post(f"/study/items/{item_id}/{action}"), "Could not update the item.")


@router.patch("/tracks/{track_id}")
async def update_track(track_id: int, request: Request):
    return await forward(
        api.patch(f"/study/tracks/{track_id}", json=await request.json()), "Could not update the track."
    )
