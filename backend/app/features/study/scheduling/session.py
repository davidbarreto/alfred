"""The daily practice session: which due items, in which order, within the day's minutes. Deterministic, no LLM."""
from dataclasses import dataclass
from typing import Literal

from app.features.study.scheduling.budget import TrackBudget

SessionMode = Literal["normal", "short", "none"]
SHORT_SESSION_MINUTES = 10

# Where an item goes inside its track: the current unit first, then due drills, open one-shots, maintenance last.
_KIND_RANK = {"drill": 1, "one_shot": 2, "maintenance": 3}


@dataclass(frozen=True)
class SessionItem:
    item_id: int
    track_id: int
    kind: str
    minutes: int
    overdue_days: int = 0
    in_current_unit: bool = False
    position: int = 0


@dataclass(frozen=True)
class SessionPick:
    item_id: int
    track_id: int
    minutes: int


def session_mode(
    *,
    paused: bool,
    rest_day: bool,
    busy_hours: float,
    busy_day_hours: float,
    overloaded: bool,
) -> tuple[SessionMode, str | None]:
    """The session's size for today and the reason when it is not normal.

    Nothing during a global pause or on a rest day; one short item on a busy day or while task overload is active.
    """
    if paused:
        return "none", "Alfred is paused"
    if rest_day:
        return "none", "Rest day"
    if overloaded:
        return "short", "Too many open tasks: a short session today"
    if busy_hours > busy_day_hours:
        return "short", "Busy day: a short session"
    return "normal", None


def _order(item: SessionItem) -> tuple:
    rank = 0 if item.in_current_unit else _KIND_RANK.get(item.kind, 4)
    return (rank, -item.overdue_days, item.position, item.item_id)


def build_session(
    mode: SessionMode, items: list[SessionItem], tracks: list[TrackBudget], daily_max_minutes: int
) -> list[SessionPick]:
    """Pick today's items from the due ones.

    Tracks go in order of deficit (share minus minutes logged this week), largest first, so a neglected track comes
    first and an over-practised one goes to the back. Paused tracks are skipped. Normal mode fills `daily_max_minutes`
    (items that do not fit are skipped); short mode is the single top item, cut to a short slot.
    """
    if mode == "none":
        return []
    ordered_tracks = sorted((t for t in tracks if not t.paused), key=lambda t: (-t.deficit, t.track_id))
    by_track: dict[int, list[SessionItem]] = {}
    for item in sorted(items, key=_order):
        by_track.setdefault(item.track_id, []).append(item)

    picks: list[SessionPick] = []
    remaining = SHORT_SESSION_MINUTES if mode == "short" else daily_max_minutes
    for track in ordered_tracks:
        for item in by_track.get(track.track_id, []):
            minutes = min(item.minutes, SHORT_SESSION_MINUTES) if mode == "short" else item.minutes
            if minutes > remaining:
                continue
            picks.append(SessionPick(item.item_id, item.track_id, minutes))
            remaining -= minutes
            if mode == "short":
                return picks
    return picks
