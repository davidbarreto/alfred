"""Path units: which unit comes next and what passing one does to its items. Pure functions."""
from datetime import datetime

from app.features.study.scheduling import practice


def next_locked(units: list) -> object | None:
    """The unit to unlock next: the first locked one by position (then id)."""
    locked = [unit for unit in units if unit.status == "locked"]
    return min(locked, key=lambda unit: (unit.position, unit.id)) if locked else None


def current_unit(units: list) -> object | None:
    return next((unit for unit in units if unit.status == "current"), None)


def reached_item_changes(unit_id: int, items: list, now: datetime) -> list[tuple[object, dict]]:
    """A passed unit's drills that were not marked reached go to spaced maintenance, so they don't fade.

    Their objective stays unreached (`objective_reached_at` untouched): the unit was passed, not each drill. One-shots,
    maintenance and retired items are left as they are.
    """
    changes = []
    for item in items:
        if item.unit_id != unit_id or item.kind != "drill" or item.retired_at is not None:
            continue
        moved = practice.to_maintenance(practice.schedule_of(item, locked=False), now)
        moved.pop("objective_reached_at")
        changes.append((item, moved))
    return changes
