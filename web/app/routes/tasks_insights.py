from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

import app.client as api
from app.templates_config import templates
from app.shared.timezone import local_today

router = APIRouter(prefix="/tasks/insights")

_WEEKDAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_TIME_TO_COMPLETE_BUCKETS = [
    ("<1h", timedelta(hours=1)),
    ("<1d", timedelta(days=1)),
    ("<3d", timedelta(days=3)),
    ("<1wk", timedelta(weeks=1)),
]
_TIME_TO_COMPLETE_OVERFLOW = ">1wk"
_OVERLOAD_DAYS = 30


def _expected_30d(rule: str) -> int:
    """Expected completions in 30 days for a given RRULE."""
    if "FREQ=DAILY" in rule:
        return 30
    if "FREQ=WEEKLY" in rule:
        for part in rule.split(";"):
            if part.startswith("BYDAY="):
                return len([d for d in part[len("BYDAY="):].split(",") if d.strip()]) * 4
        return 4
    if "FREQ=MONTHLY" in rule:
        return 1
    return 0


def _build_heatmap(completions_by_date: Counter, today: date) -> list:
    """Build a 13-week × 7-day grid for the completion heatmap."""
    start = today - timedelta(weeks=12, days=today.weekday())
    prev_month = ""
    weeks = []
    for w in range(13):
        days = []
        month_label = ""
        for d in range(7):
            dt = start + timedelta(weeks=w, days=d)
            iso = dt.isoformat()
            m = dt.strftime("%b")
            if d == 0 and m != prev_month:
                month_label = m
                prev_month = m
            days.append({
                "date": iso,
                "label": dt.strftime("%b %d"),
                "count": completions_by_date.get(iso, 0),
                "future": dt > today,
            })
        weeks.append({"days": days, "month_label": month_label})
    return weeks


def _time_to_complete_bucket(delta: timedelta) -> str:
    for label, threshold in _TIME_TO_COMPLETE_BUCKETS:
        if delta < threshold:
            return label
    return _TIME_TO_COMPLETE_OVERFLOW


def _format_duration(delta: timedelta) -> str:
    total_minutes = int(delta.total_seconds() // 60)
    days, rem_minutes = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(rem_minutes, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _build_overload(status: dict | None, history: list[dict]) -> dict:
    return {
        "status": status,
        "has_history": bool(history),
        "days_overloaded": sum(1 for day in history if day["level"] == "overloaded"),
        "days_tracked": len(history),
        "tasks_omitted": sum(day["tasks_omitted"] for day in history),
        "peak_overdue": max((day["peak_overdue"] for day in history), default=0),
        "labels": [date.fromisoformat(day["date"]).strftime("%b %d") for day in history],
        "overdue": [day["peak_overdue"] for day in history],
        "urgent": [day["peak_urgent"] for day in history],
    }


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@router.get("", response_class=HTMLResponse)
async def tasks_insights_page(request: Request):
    all_tasks, task_history, pause_history = [], [], []
    overload_status, overload_history = None, []

    for path, params, target in [
        ("/organizer/tasks", {"status": "ALL", "limit": 200}, "tasks"),
        ("/organizer/tasks/history", {"days": 90}, "task_history"),
        ("/core/pause/history", {"limit": 200}, "pause_history"),
        ("/core/overload/status", None, "overload_status"),
        ("/core/overload/history", {"days": _OVERLOAD_DAYS}, "overload_history"),
    ]:
        try:
            result = await api.get(path, params=params)
            if target == "tasks":
                all_tasks = result
            elif target == "task_history":
                task_history = result
            elif target == "pause_history":
                pause_history = result
            elif target == "overload_status":
                overload_status = result
            elif target == "overload_history":
                overload_history = result
        except httpx.HTTPError:
            pass

    today = local_today()
    today_str = today.isoformat()
    week_start = (today - timedelta(days=today.weekday())).isoformat()
    cutoff_30d = (today - timedelta(days=30)).isoformat()

    active_task_ids = {t["id"] for t in all_tasks}
    recorded = [c for c in task_history if c["task_id"] in active_task_ids]
    # A skip is not a completion: it never counts as done, and its cycle is not expected either.
    active_history = [c for c in recorded if c.get("status") != "SKIPPED"]
    skipped_30d_by_task = Counter(
        c["task_id"] for c in recorded if c.get("status") == "SKIPPED" and c["occurrence_date"] >= cutoff_30d
    )

    # ── Habit stats ─────────────────────────────────────────────
    completions_by_date: Counter = Counter(c["occurrence_date"] for c in active_history)
    completions_30d_by_task: dict[int, int] = defaultdict(int)
    done_this_week = 0
    for c in active_history:
        if c["occurrence_date"] >= cutoff_30d:
            completions_30d_by_task[c["task_id"]] += 1
        if c["occurrence_date"] >= week_start:
            done_this_week += 1

    recurring_tasks = [t for t in all_tasks if t.get("recurrence_rule")]
    for t in recurring_tasks:
        c30 = completions_30d_by_task.get(t["id"], 0)
        skipped = skipped_30d_by_task[t["id"]]
        exp = max(_expected_30d(t["recurrence_rule"]) - skipped, 0)
        t["skipped_30d"] = skipped
        t["completions_30d"] = c30
        t["expected_30d"] = exp
        t["rate_30d"] = round(c30 / exp * 100) if exp > 0 else None

    recurring_tasks.sort(key=lambda t: (-(t.get("streak") or 0), t["title"]))
    best_streak = max((t.get("streak") or 0 for t in recurring_tasks), default=0)
    missed_habits = [t for t in recurring_tasks if (t.get("missed_count") or 0) > 0]
    needs_attention = len(missed_habits)

    heatmap_weeks = _build_heatmap(completions_by_date, today)

    # ── Missed one-off tasks ──────────────────────────────────────
    missed_one_off = [
        t for t in all_tasks
        if not t.get("recurrence_rule")
        and t.get("deadline")
        and t["deadline"][:10] < today_str
        and t["status"] not in ("DONE", "CANCELLED")
    ]
    missed_one_off.sort(key=lambda t: t["deadline"])

    # ── Productivity by day of week ────────────────────────────────
    weekday_counts: Counter = Counter()
    for t in all_tasks:
        if t.get("completed_at") and t["status"] == "DONE":
            weekday_counts[date.fromisoformat(t["completed_at"][:10]).strftime("%a")] += 1
    for c in active_history:
        weekday_counts[date.fromisoformat(c["occurrence_date"]).strftime("%a")] += 1
    by_weekday = {day: weekday_counts[day] for day in _WEEKDAY_ORDER if weekday_counts[day]}

    # ── Completion rate by priority (one-off tasks only) ───────────
    priority_totals: Counter = Counter()
    priority_done: Counter = Counter()
    for t in all_tasks:
        if t.get("recurrence_rule") or t["status"] == "CANCELLED":
            continue
        priority_totals[t["priority"]] += 1
        if t["status"] == "DONE":
            priority_done[t["priority"]] += 1
    completion_rate_by_priority = {
        p: round(priority_done[p] / priority_totals[p] * 100)
        for p in ("HIGH", "MEDIUM", "LOW") if priority_totals[p]
    }

    # ── Time to complete (one-off tasks only) ───────────────────────
    time_to_complete: Counter = Counter()
    for t in all_tasks:
        if t.get("recurrence_rule") or t["status"] != "DONE" or not t.get("completed_at") or not t.get("created_at"):
            continue
        completed = datetime.fromisoformat(t["completed_at"].replace("Z", "+00:00"))
        created = datetime.fromisoformat(t["created_at"].replace("Z", "+00:00"))
        time_to_complete[_time_to_complete_bucket(completed - created)] += 1
    time_to_complete_chart = {
        label: time_to_complete[label]
        for label, _ in _TIME_TO_COMPLETE_BUCKETS + [(_TIME_TO_COMPLETE_OVERFLOW, None)]
        if time_to_complete[label]
    }

    # ── Pauses ("Take a breath") ───────────────────────────────────
    pause_rows = []
    total_paused_delta = timedelta()
    total_urgency_reset = 0
    total_deadlines_shifted = 0
    for p in pause_history:
        started = _parse_dt(p["started_at"])
        ended = _parse_dt(p["ended_at"])
        duration = ended - started
        total_paused_delta += duration
        total_urgency_reset += p["tasks_urgency_reset"]
        total_deadlines_shifted += p["tasks_deadline_shifted"]
        pause_rows.append({
            "started_at": started.strftime("%d %b, %H:%M"),
            "duration": _format_duration(duration),
            "tasks_urgency_reset": p["tasks_urgency_reset"],
            "tasks_deadline_shifted": p["tasks_deadline_shifted"],
        })

    return templates.TemplateResponse(request, "tasks_insights.html", {
        # habits
        "recurring_tasks": recurring_tasks,
        "heatmap_weeks": heatmap_weeks,
        "active_habits": len(recurring_tasks),
        "done_this_week": done_this_week,
        "best_streak": best_streak,
        "needs_attention": needs_attention,
        # missed
        "missed_one_off": missed_one_off,
        "missed_habits": missed_habits,
        # charts
        "by_weekday": by_weekday,
        "completion_rate_by_priority": completion_rate_by_priority,
        "time_to_complete": time_to_complete_chart,
        # overload
        "overload": _build_overload(overload_status, overload_history),
        "overload_days": _OVERLOAD_DAYS,
        # pauses
        "pause_rows": pause_rows,
        "total_pauses": len(pause_rows),
        "total_paused_duration": _format_duration(total_paused_delta) if pause_rows else "—",
        "total_urgency_reset": total_urgency_reset,
        "total_deadlines_shifted": total_deadlines_shifted,
    })
