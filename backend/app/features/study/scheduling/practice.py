"""How a practice item's schedule moves: due dates, what a log changes, drill to maintenance. Pure functions.

Dates are local calendar dates; stored instants are timezone-aware UTC. A missed day leaves an item due: nothing here
escalates or counts a miss.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timezone

from app.features.study.scheduling.cadence import first_on_or_after, next_after
from app.shared.srs import CardState, Rating, State, next_card_state
from app.shared.utils.timezone import local_timezone

DEFAULT_RATING = Rating.GOOD


@dataclass(frozen=True)
class ItemSchedule:
    """The scheduling fields of an item, as stored."""

    kind: str
    cadence_rule: str | None
    anchor: date
    fsrs_state: str | None
    stability: float | None
    difficulty: float | None
    due_at: datetime | None
    last_review_at: datetime | None
    repetitions: int
    lapses: int
    retired_at: datetime | None = None
    snoozed_until: date | None = None
    # The item belongs to a path unit that is not unlocked yet: never due, costs nothing.
    unit_locked: bool = False


def local_midnight_utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=local_timezone()).astimezone(timezone.utc)


def to_local_date(moment: datetime) -> date:
    if moment.tzinfo is None:
        return moment.date()
    return moment.astimezone(local_timezone()).date()


def local_to_utc(naive_local: datetime) -> datetime:
    return naive_local.replace(tzinfo=local_timezone()).astimezone(timezone.utc)


def _card(schedule: ItemSchedule) -> CardState:
    if schedule.fsrs_state is None or schedule.stability is None or schedule.difficulty is None:
        return CardState(0.0, 0.0, datetime.now(timezone.utc), None, 0, 0, 0, State.NEW)
    return CardState(
        stability=schedule.stability,
        difficulty=schedule.difficulty,
        due_at=schedule.due_at or datetime.now(timezone.utc),
        last_review_at=schedule.last_review_at,
        repetitions=schedule.repetitions,
        lapses=schedule.lapses,
        consecutive_failures=0,
        state=schedule.fsrs_state,
    )


def _fsrs_fields(card: CardState) -> dict:
    return {
        "fsrs_state": card.state,
        "stability": card.stability,
        "difficulty": card.difficulty,
        "due_at": card.due_at,
        "last_review_at": card.last_review_at,
        "repetitions": card.repetitions,
        "lapses": card.lapses,
    }


def initial_due_at(kind: str, cadence_rule: str | None, today: date) -> datetime | None:
    """When a new item first comes due: a drill on its first cadence day, maintenance right away, a one-shot never
    (it is open until logged)."""
    if kind == "drill" and cadence_rule:
        return local_midnight_utc(first_on_or_after(cadence_rule, today, today))
    if kind == "maintenance":
        return local_midnight_utc(today)
    return None


def after_log(schedule: ItemSchedule, done_at: datetime, rating: int | None) -> dict:
    """Field changes caused by a practice log. `done_at` is local naive (it may be backdated)."""
    done_utc = local_to_utc(done_at)
    last_review = done_utc if schedule.last_review_at is None else max(schedule.last_review_at, done_utc)
    if schedule.kind == "maintenance":
        card = next_card_state(_card(schedule), Rating(rating or DEFAULT_RATING), done_utc)
        return _fsrs_fields(card) | {"last_review_at": last_review}
    changes: dict = {"last_review_at": last_review, "repetitions": schedule.repetitions + 1}
    if schedule.kind == "drill" and schedule.cadence_rule:
        changes["due_at"] = local_midnight_utc(next_after(schedule.cadence_rule, schedule.anchor, done_at.date()))
    return changes


def to_maintenance(schedule: ItemSchedule, now: datetime) -> dict:
    """A reached objective moves the item to spaced maintenance, scheduled as if it had just been recalled."""
    card = next_card_state(_card(schedule), DEFAULT_RATING, now)
    return _fsrs_fields(card) | {"kind": "maintenance", "cadence_rule": None, "objective_reached_at": now}


def is_due(schedule: ItemSchedule, today: date) -> bool:
    if schedule.retired_at is not None or schedule.unit_locked:
        return False
    if schedule.snoozed_until is not None and today < schedule.snoozed_until:
        return False
    if schedule.kind == "one_shot":
        return schedule.last_review_at is None
    if schedule.due_at is None:
        return True
    return to_local_date(schedule.due_at) <= today


def unit_locked(item) -> bool:
    """Whether a stored item waits in a locked path unit (its `unit` relationship is always loaded)."""
    return item.unit_id is not None and item.unit is not None and item.unit.status == "locked"


def schedule_of(item, locked: bool | None = None) -> ItemSchedule:
    """The scheduling view of a stored plan item (anchored on the local day it was created).

    `locked` overrides the unit's stored status (e.g. to price a path as if its first unit were already unlocked).
    """
    return ItemSchedule(
        kind=item.kind,
        cadence_rule=item.cadence_rule,
        anchor=to_local_date(item.created_at),
        fsrs_state=item.fsrs_state,
        stability=item.stability,
        difficulty=item.difficulty,
        due_at=item.due_at,
        last_review_at=item.last_review_at,
        repetitions=item.repetitions,
        lapses=item.lapses,
        retired_at=item.retired_at,
        snoozed_until=item.snoozed_until,
        unit_locked=unit_locked(item) if locked is None else locked,
    )
