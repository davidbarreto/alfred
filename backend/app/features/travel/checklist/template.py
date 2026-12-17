"""Pure rules for the pre-trip checklist template stored in core.settings. No DB or IO.

Key format: `travel.checklist.<anchor>.<slug>`; the value is a signed day offset from the trip's start or end date, or,
for the `flight`, `stay` and `visit` anchors, from each flight's departure, stay's check-in or planned visit (one task
each). A `visit` value also lists the place kinds it applies to: `-14:museum,venue`.
"""
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal

from app.features.location.places.constants import PLACE_KINDS

logger = logging.getLogger(__name__)

KEY_PREFIX = "travel.checklist."
SEEDED_KEY = "travel.checklist_seeded"

Anchor = Literal["start", "end", "flight", "stay", "visit"]
ANCHORS: tuple[Anchor, ...] = ("start", "end", "flight", "stay", "visit")
# The anchors counted from the trip's own dates: one task per trip.
TRIP_ANCHORS: tuple[Anchor, ...] = ("start", "end")

SLUG_PATTERN = re.compile(r"^[a-z0-9_-]+$")


@dataclass(frozen=True)
class ChecklistItem:
    anchor: Anchor
    slug: str
    offset_days: int
    # Place kinds a `visit` item applies to; empty for every other anchor.
    kinds: tuple[str, ...] = ()

    @property
    def title(self) -> str:
        return self.slug.replace("-", " ").replace("_", " ")

    @property
    def key(self) -> str:
        return make_key(self.anchor, self.slug)

    @property
    def value(self) -> str:
        return f"{self.offset_days}:{','.join(self.kinds)}" if self.kinds else str(self.offset_days)


# Written the first time the template is read.
DEFAULT_ITEMS: tuple[ChecklistItem, ...] = (
    ChecklistItem("start", "passport-validity", -60),
    ChecklistItem("start", "travel-insurance", -30),
    ChecklistItem("start", "currency", -14),
    ChecklistItem("start", "sim-or-esim", -7),
    ChecklistItem("start", "plug-adapter", -7),
    ChecklistItem("end", "link-trip-charges", 2),
    ChecklistItem("end", "unpack-and-laundry", 1),
    ChecklistItem("flight", "online-check-in", -1),
    ChecklistItem("stay", "hotel-check-in", -1),
    ChecklistItem("visit", "buy-tickets", -14, ("museum", "attraction", "venue", "activity")),
    ChecklistItem("visit", "book-table", -3, ("restaurant",)),
)


def make_key(anchor: str, slug: str) -> str:
    return f"{KEY_PREFIX}{anchor}.{slug}"


def parse_items(values: dict[str, str]) -> list[ChecklistItem]:
    """Template items from raw settings; malformed ones are skipped with a WARNING, never raised."""
    items: list[ChecklistItem] = []
    for key, raw in values.items():
        if not key.startswith(KEY_PREFIX):
            continue
        anchor, _, slug = key[len(KEY_PREFIX):].partition(".")
        if anchor not in ANCHORS or not slug:
            logger.warning("Checklist item ignored: key=%s has no valid anchor and name", key)
            continue
        days, _, listed = raw.partition(":")
        try:
            offset = int(days.strip())
        except ValueError:
            logger.warning("Checklist item ignored: key=%s value is not an integer", key)
            continue
        kinds = tuple(k for k in (part.strip() for part in listed.split(",")) if k in PLACE_KINDS)
        if anchor == "visit" and not kinds:
            logger.warning("Checklist item ignored: key=%s names no known place kind", key)
            continue
        items.append(ChecklistItem(anchor, slug, offset, kinds if anchor == "visit" else ()))  # type: ignore[arg-type]
    return sorted(items, key=lambda i: (ANCHORS.index(i.anchor), i.offset_days, i.slug))


def due_date(item: ChecklistItem, start: date, end: date, today: date) -> date:
    """The anchor date plus the offset; a date already past is moved to today."""
    base = start if item.anchor == "start" else end
    return max(base + timedelta(days=item.offset_days), today)


def timed_due(item: ChecklistItem, moment: datetime, now: datetime) -> datetime:
    """The flight, check-in or visit moment plus the offset, at the same time of day (-1 = 24 hours before). Both are
    naive local times.

    A due time already past is moved to the end of today, but never beyond the moment itself."""
    due = moment + timedelta(days=item.offset_days)
    if due >= now:
        return due
    return min(datetime.combine(now.date(), time(23, 59)), moment)
