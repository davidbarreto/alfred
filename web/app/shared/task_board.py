"""What the tasks page shows for each row of the backend's task board (`GET /organizer/tasks/board`)."""
from datetime import date, timedelta

# key, label, open on first load
_GROUPS = (
    ("today", "Today", True),
    ("this_week", "This week", True),
    ("next_30_days", "Next 30 days", False),
    ("later", "Later", False),
    ("no_date", "No date", False),
    ("done", "Done & skipped", False),
)


def _interval(rule: str) -> int:
    for part in rule.split(";"):
        if part.startswith("INTERVAL=") and part[9:].isdigit():
            return int(part[9:])
    return 1


def cadence(rule: str | None) -> str | None:
    if not rule:
        return None
    interval = _interval(rule)
    for freq, single, plural in (("DAILY", "daily", "days"), ("WEEKLY", "weekly", "weeks"),
                                 ("MONTHLY", "monthly", "months"), ("YEARLY", "yearly", "years")):
        if f"FREQ={freq}" in rule:
            # Daily and weekly rows keep the short name, whatever the interval.
            return f"every {interval} {plural}" if interval > 1 and freq in ("MONTHLY", "YEARLY") else single
    return "recurring"


def repeats(rule: str | None) -> str:
    """The value of the Repeats filter a task falls under."""
    if not rule:
        return "one-off"
    if "FREQ=DAILY" in rule:
        return "daily"
    return "weekly" if "FREQ=WEEKLY" in rule else "monthly"


def open_tags(board: dict) -> list[str]:
    """The tags the tag filter offers: those of tasks that are still open."""
    tags = {tag for key, _, _ in _GROUPS for task in board[key] if task["status"] not in ("DONE", "CANCELLED") for tag in task["tags"]}
    return sorted(tags, key=str.lower)


def short_day(value: date, today: date) -> str:
    text = f"{value.day} {value:%b}"
    return text if value.year == today.year else f"{text} {value.year}"


def _has_fixed_day(task: dict) -> bool:
    """Whether the due day says more than the cadence does."""
    rule = task.get("recurrence_rule")
    if not rule:
        return True
    if "FREQ=DAILY" in rule:
        return False
    if "FREQ=WEEKLY" in rule:
        return "BYDAY=" in rule
    return bool(task.get("deadline"))


def day_label(task: dict, today: date) -> tuple[str, str] | None:
    """The day shown on a closed row and its tone: `late`, `soon` or `plain`."""
    if not task.get("due_on") or not _has_fixed_day(task):
        return None
    due = date.fromisoformat(task["due_on"])
    if task.get("missed"):
        return f"Missed {due:%A}", "late"
    if due < today:
        return f"Overdue · {short_day(due, today)}", "late"
    if due == today:
        return "Today", "late"
    if due == today + timedelta(days=1):
        return "Tomorrow", "soon"
    if due <= today + timedelta(days=6 - today.weekday()):
        return f"{due:%A}", "plain"
    return short_day(due, today), "plain"


def _edge(task: dict) -> str | None:
    if task.get("urgency") == "URGENT":
        return "bg-[#E24B4A]"
    return {"HIGH": "bg-[#BA7517]", "MEDIUM": "bg-[#378ADD]"}.get(task.get("priority"))


def _skipped(task: dict) -> str | None:
    """The label of a row closed without being done."""
    if task.get("status") == "CANCELLED":
        return "Won't do"
    return "Skipped" if task.get("is_skipped_in_cycle") else None


def _row(task: dict, today: date) -> dict:
    """The task itself (the edit form reads it) and, apart, what only the row needs."""
    last_done = task.get("last_done_on")
    place_time = [task.get("context"), f"{task['estimate_minutes']} min" if task.get("estimate_minutes") else None]
    return {
        "task": task,
        "done": task.get("status") in ("DONE", "CANCELLED") or bool(task.get("is_done_in_cycle")),
        "skipped": _skipped(task),
        "day": day_label(task, today),
        "cadence": cadence(task.get("recurrence_rule")),
        "repeats": repeats(task.get("recurrence_rule")),
        "place_time": " · ".join(p for p in place_time if p),
        "edge": _edge(task),
        "last_done": short_day(date.fromisoformat(last_done), today) if last_done else None,
    }


def board_groups(board: dict, today: date) -> list[dict]:
    """The groups to draw, in order. An empty group is left out, except Done: it links to the older ones."""
    return [
        {"key": key, "label": label, "open": is_open, "rows": [_row(t, today) for t in board[key]]}
        for key, label, is_open in _GROUPS
        if board[key] or key == "done"
    ]
