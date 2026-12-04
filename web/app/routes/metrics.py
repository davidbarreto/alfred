import asyncio
from datetime import date, timedelta
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

import app.client as api
from app.shared.forward import forward, safe_get
from app.shared.timezone import local_today
from app.templates_config import templates

router = APIRouter(prefix="/metrics")

_HISTORY_PAGE_SIZE = 15
_QUICK_ACTIONS = ("start", "stop", "log")
_WINDOWS = {
    "": "All time",
    "30d": "Last 30 days",
    "90d": "Last 90 days",
    "this-month": "This month",
    "last-month": "Last month",
    "this-quarter": "This quarter",
    "last-quarter": "Last quarter",
    "this-year": "This year",
    "last-year": "Last year",
}
_KIND_LABEL = {"duration": "timer", "value": "value", "count": "count"}
_PERIODS = ("day", "week", "month", "year")
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _pagination(items: list, offset: int) -> tuple[list, bool, bool]:
    has_next = len(items) > _HISTORY_PAGE_SIZE
    return items[:_HISTORY_PAGE_SIZE], has_next, offset > 0


def _seg(name: str) -> str:
    """A series name as one URL path segment, so it can never alter the backend path."""
    return quote(name, safe="")


def _int_param(raw: str | None, default: int | None = None) -> int | None:
    try:
        return max(0, int(raw)) if raw not in (None, "") else default
    except ValueError:
        return default


def _date_param(raw: str | None) -> date | None:
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def _quarter_start(day: date) -> date:
    return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)


def _window_range(window: str, today: date) -> tuple[date | None, date | None]:
    """The local [from, to] days of a preset window (both inclusive); None is an open end."""
    month = today.replace(day=1)
    quarter = _quarter_start(today)
    ranges = {
        "30d": (today - timedelta(days=29), None),
        "90d": (today - timedelta(days=89), None),
        "this-month": (month, None),
        "last-month": ((month - timedelta(days=1)).replace(day=1), month - timedelta(days=1)),
        "this-quarter": (quarter, None),
        "last-quarter": (_quarter_start(quarter - timedelta(days=1)), quarter - timedelta(days=1)),
        "this-year": (today.replace(month=1, day=1), None),
        "last-year": (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)),
    }
    return ranges.get(window, (None, None))


def _resolve_window(params) -> tuple[str, date | None, date | None]:
    """The view's window from the query: custom `from`/`to` dates win over a preset `window`.

    Returns the selected key ("custom" for dates), and the inclusive local from/to days.
    """
    start, end = _date_param(params.get("from")), _date_param(params.get("to"))
    if start and end and start > end:
        start, end = end, start
    if start or end:
        return "custom", start, end
    window = params.get("window", "")
    window = window if window in _WINDOWS else ""
    return (window, *_window_range(window, local_today()))


def _view_url(name: str, tag: str | None, window: str = "", start: date | None = None, end: date | None = None) -> str:
    query = {"tag": tag, "window": window or None, "from": start and start.isoformat(), "to": end and end.isoformat()}
    encoded = urlencode({k: v for k, v in query.items() if v})
    return f"/metrics/{_seg(name)}" + (f"?{encoded}" if encoded else "")


def _range_label(start: date | None, end: date | None) -> str:
    def fmt(day: date) -> str:
        return f"{day.day} {day:%b %Y}"

    if start and end:
        return fmt(start) if start == end else f"{fmt(start)} – {fmt(end)}"
    if start:
        return f"Since {fmt(start)}"
    return f"Until {fmt(end)}" if end else ""


def _daily_chart(
    kind: str, daily: dict | None, start: date | None = None, end: date | None = None
) -> dict | None:
    """Chart.js inputs for a value or count series.

    Value series get one label per measured local day (a missing weigh-in is not a zero). Count series get the
    events per day, week, month and year, each with a zero for every period without events so the bars show
    the gaps; the page switches between them. The bars span the window when one is set (never past today),
    otherwise the first event up to today.
    """
    points = (daily or {}).get("points") or []
    if kind not in ("value", "count") or not points:
        return None
    by_day = {p["date"]: p for p in points}
    if kind == "value":
        labels = [p["date"] for p in points]
        return {
            "kind": kind,
            "labels": labels,
            "total": [by_day[d]["total"] for d in labels],
            "mean": [by_day[d]["mean"] for d in labels],
        }
    today = local_today()
    first = start or date.fromisoformat(points[0]["date"])
    last = min(end, today) if end else max(date.fromisoformat(points[-1]["date"]), today)
    counts = {date.fromisoformat(p["date"]): p["n"] for p in points}
    periods = {period: _count_buckets(counts, first, last, period) for period in _PERIODS}
    periods["weekday"] = _count_by_weekday(counts)
    return {"kind": kind, "periods": periods}


def _count_by_weekday(counts: dict[date, int]) -> dict:
    """Total events on each local weekday, Monday first; weekdays without events are zero."""
    totals = [0] * 7
    for day, n in counts.items():
        totals[day.weekday()] += n
    return {"labels": list(_WEEKDAYS), "n": totals}


def _period_start(day: date, period: str) -> date:
    if period == "week":
        return day - timedelta(days=day.weekday())
    if period == "month":
        return day.replace(day=1)
    if period == "year":
        return day.replace(month=1, day=1)
    return day


def _next_period(start: date, period: str) -> date:
    if period == "week":
        return start + timedelta(days=7)
    if period == "month":
        return date(start.year + start.month // 12, start.month % 12 + 1, 1)
    if period == "year":
        return date(start.year + 1, 1, 1)
    return start + timedelta(days=1)


def _period_label(start: date, period: str) -> str:
    """Days and weeks (by their Monday) as ISO dates, months as YYYY-MM, years as YYYY."""
    if period == "month":
        return start.strftime("%Y-%m")
    if period == "year":
        return str(start.year)
    return start.isoformat()


def _count_buckets(counts: dict[date, int], first: date, last: date, period: str) -> dict:
    """Events per local day, Monday-based week, month or year from first to last, empty periods as zero."""
    totals: dict[date, int] = {}
    for day, n in counts.items():
        key = _period_start(day, period)
        totals[key] = totals.get(key, 0) + n
    starts, start = [], _period_start(first, period)
    while start <= last:
        starts.append(start)
        start = _next_period(start, period)
    return {"labels": [_period_label(s, period) for s in starts], "n": [totals.get(s, 0) for s in starts]}


@router.get("", response_class=HTMLResponse)
async def metrics_page(request: Request):
    series = await safe_get("/metrics/series")
    open_entries = await safe_get("/metrics/entries/open", default=[])
    cards = []
    if series is not None:
        stats = await asyncio.gather(
            *[safe_get(f"/metrics/series/{_seg(s['name'])}/stats") if s["entry_count"] else _none() for s in series]
        )
        running = {e["series_name"]: e for e in open_entries}
        cards = [{"series": s, "stats": st, "running": running.get(s["name"])} for s, st in zip(series, stats)]
    return templates.TemplateResponse(request, "metrics.html", {
        "available": series is not None,
        "cards": cards,
        "kind_label": _KIND_LABEL,
    })


async def _none() -> None:
    return None


# Static paths are registered before "/{name}" so they aren't read as a series name.

@router.post("/series")
async def create_series(request: Request):
    return await forward(api.post("/metrics/series", json=await request.json()), "Could not create the series.")


@router.patch("/series/{name}")
async def update_series(name: str, request: Request):
    return await forward(
        api.patch(f"/metrics/series/{_seg(name)}", json=await request.json()), "Could not update the series."
    )


@router.delete("/series/{name}")
async def delete_series(name: str):
    """Delete the series with all its entries; the page asks for confirmation first."""
    return await forward(api.delete(f"/metrics/series/{_seg(name)}?force=true"), "Could not delete the series.")


@router.post("/quick/{action}")
async def quick_action(action: str, request: Request):
    if action not in _QUICK_ACTIONS:
        return JSONResponse({"error": "Unknown action."}, status_code=404)
    return await forward(
        api.post(f"/metrics/quick/{action}", json=await request.json(), timeout=15.0),
        "Could not reach the metrics service.",
    )


@router.post("/entries")
async def create_entry(request: Request):
    return await forward(api.post("/metrics/entries", json=await request.json()), "Could not add the entry.")


@router.post("/entries/{entry_id}/discard")
async def discard_entry(entry_id: int):
    return await forward(api.post(f"/metrics/entries/{entry_id}/discard"), "Could not discard the entry.")


@router.get("/{name}", response_class=HTMLResponse)
async def series_page(name: str, request: Request):
    tag = request.query_params.get("tag") or None
    window, start, end = _resolve_window(request.query_params)
    series = await safe_get(f"/metrics/series/{_seg(name)}")
    if series is None:
        return RedirectResponse("/metrics", status_code=302)
    query = {"tag": tag, "from_date": start and start.isoformat(), "to_date": end and end.isoformat()}
    params = {k: v for k, v in query.items() if v}
    stats, open_entries, tags, daily = await asyncio.gather(
        safe_get(f"/metrics/series/{_seg(name)}/stats", params=params),
        safe_get("/metrics/entries/open", default=[]),
        safe_get("/metrics/tags", default=[]),
        safe_get(f"/metrics/series/{_seg(name)}/daily", params=params) if series["kind"] != "duration" else _none(),
    )
    return templates.TemplateResponse(request, "metrics_series.html", {
        "series": series,
        "stats": stats,
        "chart": _daily_chart(series["kind"], daily, start, end),
        "running": next((e for e in open_entries if e["series_name"] == series["name"]), None),
        "tag_options": [t["name"] for t in tags],
        "selected_tag": tag,
        "window": window,
        "window_chips": [
            {"label": label, "href": _view_url(series["name"], tag, key), "active": key == window}
            for key, label in _WINDOWS.items()
        ],
        "range_from": start,
        "range_to": end,
        "range_label": _range_label(start, end),
    })


@router.get("/{name}/history", response_class=HTMLResponse)
async def history_section(name: str, request: Request):
    offset = _int_param(request.query_params.get("offset"), 0) or 0
    tag = request.query_params.get("tag") or None
    params = {"series": name, "limit": _HISTORY_PAGE_SIZE + 1, "offset": offset}
    if tag:
        params["tag"] = tag
    raw = await safe_get("/metrics/entries", params=params, default=[])
    entries, has_next, has_prev = _pagination(raw or [], offset)
    series = await safe_get(f"/metrics/series/{_seg(name)}") or {"name": name, "kind": "duration", "unit": None}
    return templates.TemplateResponse(request, "_metrics_history.html", {
        "series": series,
        "entries": entries,
        "history_offset": offset,
        "history_has_next": has_next,
        "history_has_prev": has_prev,
        "page_size": _HISTORY_PAGE_SIZE,
        "tag": tag or "",
    })
