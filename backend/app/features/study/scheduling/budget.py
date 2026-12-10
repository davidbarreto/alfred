"""Weekly budget and balance between tracks. Pure functions; "week" is Monday-based and local."""
from dataclasses import dataclass
from datetime import date, timedelta

from app.features.study.scheduling.cadence import sessions_per_week
from app.features.study.scheduling.practice import ItemSchedule, to_local_date


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def weekly_cost(schedule: ItemSchedule, minutes: int, today: date) -> int:
    """Minutes the item asks for in the week containing `today`.

    Drill: minutes x cadence sessions. Maintenance: minutes x sessions expected from its due date and interval (cheaper
    as items settle). One-shot: its minutes once while open. Retired items and items of a locked path unit cost nothing
    (otherwise a long path would never fit its track's share).
    """
    if schedule.retired_at is not None or schedule.unit_locked:
        return 0
    if schedule.kind == "one_shot":
        return minutes if schedule.last_review_at is None else 0
    if schedule.kind == "drill":
        return minutes * sessions_per_week(schedule.cadence_rule or "FREQ=DAILY")
    return minutes * _maintenance_sessions(schedule, today)


def _maintenance_sessions(schedule: ItemSchedule, today: date) -> int:
    end = week_start(today) + timedelta(days=6)
    if schedule.due_at is None:
        return 1
    first = max(to_local_date(schedule.due_at), week_start(today))
    if first > end:
        return 0
    interval = max(1, round(schedule.stability or 1))
    return (end - first).days // interval + 1


@dataclass(frozen=True)
class TrackBudget:
    track_id: int
    name: str
    share: int
    logged: int
    committed: int
    paused: bool

    @property
    def deficit(self) -> int:
        return self.share - self.logged

    @property
    def free(self) -> int:
        return self.share - self.committed


def track_shares(
    explicit: dict[int, int | None], weekly_budget: int, reserved: int = 0
) -> dict[int, int]:
    """Each track's weekly share: its own `weekly_minutes`, else an even split of what the explicit shares leave.

    `reserved` minutes (language's quota) come off the budget first. Shares never total more than the budget: when the
    explicit ones do, they are scaled down.
    """
    available = max(0, weekly_budget - reserved)
    fixed = {tid: minutes for tid, minutes in explicit.items() if minutes is not None}
    fixed_total = sum(fixed.values())
    if fixed_total > available and fixed_total > 0:
        fixed = {tid: minutes * available // fixed_total for tid, minutes in fixed.items()}
        fixed_total = sum(fixed.values())
    open_tracks = [tid for tid, minutes in explicit.items() if minutes is None]
    even = (available - fixed_total) // len(open_tracks) if open_tracks else 0
    return {tid: fixed.get(tid, even) for tid in explicit}


def fit_message(track_name: str, cost: int, committed: int, share: int) -> str | None:
    """None when a plan costing `cost` a week fits the track's share, else by how much it goes over. The share is a
    guide, not a limit: the note informs, it never blocks."""
    over = committed + cost - share
    if over <= 0:
        return None
    return f"{track_name}: {over} min/week over its {share} min share"
