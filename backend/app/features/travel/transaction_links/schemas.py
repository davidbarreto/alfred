from datetime import datetime
from decimal import Decimal
from typing import Literal, TypeAlias

from pydantic import BaseModel

LinkKind: TypeAlias = Literal["legs", "stays", "visits"]


class TransactionLinkCreate(BaseModel):
    transaction_id: int


class LinkedTransaction(BaseModel):
    id: int
    date: datetime
    merchant: str | None
    description: str | None
    bank_description: str | None = None
    type: str
    amount: Decimal
    currency: str
    amount_eur: Decimal | None

    model_config = {"from_attributes": True}


class Cost(BaseModel):
    """What linked transactions add up to. Expenses count up, refunds (income) count down, in EUR."""

    total_eur: Decimal = Decimal("0.00")
    transaction_count: int = 0
    # Linked transactions with no EUR amount yet: reported, never silently counted as zero.
    unconverted_count: int = 0


class TaggedTransaction(LinkedTransaction):
    """A charge carrying one of the trip's default tags; `linked` says a leg, stay or visit already counts it."""

    linked: bool


class TaggedTransactions(BaseModel):
    """`cost` covers only the tagged charges that are not linked, because linked ones are already in the trip cost."""

    transactions: list[TaggedTransaction]
    cost: Cost


class LinkedTransactions(BaseModel):
    transactions: list[LinkedTransaction]
    cost: Cost


ChargePart: TypeAlias = Literal["linked", "tagged", "overall"]


class KindCost(Cost):
    kind: str


class EntityCost(Cost):
    id: int


class TripCosts(BaseModel):
    """`total` counts each transaction once however many items it is linked to; `by_kind` groups legs by mode,
    stays as `lodging` and visits by place kind, so a charge linked under two kinds appears under both."""

    total: Cost
    # Charges carrying the trip's default tags that no leg, stay or visit is linked to: a separate part, not in `total`.
    tagged: Cost = Cost()
    # `total` plus `tagged`: every charge counted once.
    overall: Cost = Cost()
    by_kind: list[KindCost]
    legs: list[EntityCost]
    stays: list[EntityCost]
    visits: list[EntityCost]


class PlaceCosts(BaseModel):
    """Lifetime cost of a place: its visits plus (for a hotel) its stays."""

    total: Cost
    # Cost of each visit that has linked charges (visits with none are left out).
    visits: list[EntityCost] = []


class LocationCosts(BaseModel):
    """Spend of a city or country: `linked` = charges linked to a stay or visit at its places, `tagged` = charges
    carrying all of its default tags that no leg, stay or visit is linked to (no date window), `overall` = both."""

    linked: Cost = Cost()
    tagged: Cost = Cost()
    overall: Cost = Cost()


class ApplyDefaultTagsResult(BaseModel):
    tags: list[str]
    # Transaction-tag rows added; expenses that already carried a tag are not counted for it.
    added: int
    # Transaction-tag rows taken off: place tags that no longer apply, and the trip tags of unmarked charges.
    removed: int = 0
    # Charges marked (carrying the trip's tags afterwards) and charges whose trip tags were taken off.
    tagged: int = 0
    untagged: int = 0


TripTagReason: TypeAlias = Literal["linked", "tagged", "home", "trip_day"]


class TripTagCandidate(BaseModel):
    """An expense *Apply default tags* may tag: dated in the trip or its stays, or linked to it."""
    transaction_id: int
    date: datetime
    amount: Decimal
    currency: str
    text: str
    category_name: str | None = None
    tags: list[str]
    add: list[str]
    """What marking it adds: the trip tags of its day and its place."""
    remove: list[str]
    """What marking it takes off (place tags that no longer apply)."""
    unmark_remove: list[str]
    """What leaving it unmarked takes off (its trip and place tags); empty when it carries none."""
    selected: bool
    reason: TripTagReason
    """Why it starts marked or not: `linked` to the trip, already `tagged` with it, looks like `home` life (its
    merchant shows up often away from any trip), or a plain `trip_day` charge."""


class TripTagPreview(BaseModel):
    trip_id: int
    tags: list[str]
    candidates: list[TripTagCandidate]


class ApplyDefaultTagsRequest(BaseModel):
    transaction_ids: list[int] | None = None
    """The charges to mark; the others listed by the preview lose the trip's tags. None marks the preview's default
    selection, which never takes tags off."""


class TripSpend(BaseModel):
    """What one trip cost, by the trip `Cost` card's rule: `linked` (each charge once), `tagged` (tagged, not
    linked), `overall` (both) and the linked part by kind."""

    linked: Cost
    tagged: Cost
    overall: Cost
    by_kind: list[KindCost] = []
