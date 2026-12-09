"""The daily practice session: which due items, in which order, within the day's minutes. Deterministic, no LLM."""
from dataclasses import dataclass
from typing import Literal

from app.features.study.scheduling.budget import TrackBudget

SessionMode = Literal["normal", "short", "none"]
SHORT_SESSION_MINUTES = 10

# Where an item goes inside a track without a path: due drills, open one-shots, maintenance last.
_KIND_RANK = {"drill": 1, "one_shot": 2, "maintenance": 3}

# Inside a track with a current path unit: warm-up, the unit's exercises, the application, then the rest.
_PATH_ROLE_RANK = {"warmup": 0, "exercise": 1, None: 1, "application": 2}
_PATH_KIND_RANK = {"drill": 3, "one_shot": 4, "maintenance": 5}
# A track following a path gets at most this many maintenance items a day, so review never crowds out the unit.
PATH_MAINTENANCE_CAP = 1


@dataclass(frozen=True)
class SessionItem:
    item_id: int
    track_id: int
    kind: str
    minutes: int
    overdue_days: int = 0
    # In the current unit of an active path, or a path-wide item (no unit) of a path that has a current unit.
    in_current_unit: bool = False
    position: int = 0
    role: str | None = None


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


def _rank(item: SessionItem, path_track: bool) -> int:
    if not path_track:
        return _KIND_RANK.get(item.kind, 4)
    if item.kind == "maintenance":
        return _PATH_KIND_RANK["maintenance"]
    if item.in_current_unit:
        return _PATH_ROLE_RANK.get(item.role, 1)
    return _PATH_KIND_RANK.get(item.kind, 6)


def order_track_items(items: list[SessionItem], path_track: bool) -> list[SessionItem]:
    """One track's due items in practice order; a track following a path keeps only its most overdue maintenance item.

    With a path: warm-up, current-unit exercises, application (unit or path-wide), other due drills, open one-shots,
    then one maintenance item. Without: drills, one-shots, maintenance. Ties: most overdue, then position.
    """
    ordered = sorted(items, key=lambda i: (_rank(i, path_track), -i.overdue_days, i.position, i.item_id))
    if not path_track:
        return ordered
    kept, maintenance = [], 0
    for item in ordered:
        if item.kind == "maintenance":
            maintenance += 1
            if maintenance > PATH_MAINTENANCE_CAP:
                continue
        kept.append(item)
    return kept


def build_session(
    mode: SessionMode,
    items: list[SessionItem],
    tracks: list[TrackBudget],
    daily_max_minutes: int,
    path_track_ids: frozenset[int] = frozenset(),
) -> list[SessionPick]:
    """Pick today's items from the due ones.

    Tracks go in order of deficit (share minus minutes logged this week), largest first, so a neglected track comes
    first and an over-practised one goes to the back. Paused tracks are skipped. Inside a track, items follow
    `order_track_items` (`path_track_ids`: tracks with a current path unit). Normal mode fills `daily_max_minutes`
    (items that do not fit are skipped); short mode is the single top item, cut to a short slot.
    """
    if mode == "none":
        return []
    ordered_tracks = sorted((t for t in tracks if not t.paused), key=lambda t: (-t.deficit, t.track_id))
    by_track: dict[int, list[SessionItem]] = {}
    for item in items:
        by_track.setdefault(item.track_id, []).append(item)

    picks: list[SessionPick] = []
    remaining = SHORT_SESSION_MINUTES if mode == "short" else daily_max_minutes
    for track in ordered_tracks:
        track_items = order_track_items(by_track.get(track.track_id, []), track.track_id in path_track_ids)
        for item in track_items:
            minutes = min(item.minutes, SHORT_SESSION_MINUTES) if mode == "short" else item.minutes
            if minutes > remaining:
                continue
            picks.append(SessionPick(item.item_id, item.track_id, minutes))
            remaining -= minutes
            if mode == "short":
                return picks
    return picks


def track_session(
    items: list[SessionItem], path_track: bool, slot_minutes: int
) -> tuple[list[SessionPick], list[SessionItem]]:
    """One track practised on demand (the session page's track tab): its due items in practice order, filling the
    track's daily slot (weekly share / 7). Ignores the day's mode: practising off-plan is never blocked, it counts.

    Returns the picks and the rest of the due items, in order, to offer as extra.
    """
    picks: list[SessionPick] = []
    extras: list[SessionItem] = []
    remaining = slot_minutes
    for item in order_track_items(items, path_track):
        if item.minutes <= remaining:
            picks.append(SessionPick(item.item_id, item.track_id, item.minutes))
            remaining -= item.minutes
        else:
            extras.append(item)
    if not picks and extras:  # a slot smaller than the first item still gets that item
        first = extras.pop(0)
        picks.append(SessionPick(first.item_id, first.track_id, first.minutes))
    return picks, extras
