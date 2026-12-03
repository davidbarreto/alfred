import logging
from datetime import datetime, time, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.travel.default_tags import TripDefaultTagService
from app.features.travel.default_tags import parse_default_tag_names
from app.features.travel.errors import TravelNotFoundError
from app.features.travel.legs.repository import LegRepository
from app.features.travel.stays.repository import StayRepository
from app.features.travel.transaction_links.repository import TransactionLinkRepository
from app.features.travel.transaction_links.schemas import (
    ChargePart,
    Cost,
    EntityCost,
    KindCost,
    LinkedTransaction,
    LinkedTransactions,
    LinkKind,
    PlaceCosts,
    TaggedTransaction,
    TaggedTransactions,
    TripCosts,
    TripSpend,
)
from app.features.travel.settings_service import TravelSettingsService
from app.features.travel.trips.repository import TripRepository
from app.features.travel.places.repository import TravelPlaceRepository
from app.features.travel.visits.repository import VisitRepository

logger = logging.getLogger(__name__)


_NO_COST = (Decimal("0.00"), 0, 0)


class TransferNotLinkableError(ValueError):
    """Transfers move money between the user's own accounts; they are not a trip cost."""


def _cost(row: tuple[Decimal, int, int]) -> Cost:
    total, count, unconverted = row
    return Cost(total_eur=total, transaction_count=count, unconverted_count=unconverted)


def _signed_eur(t: TaggedTransaction) -> Decimal:
    if t.amount_eur is None:
        return Decimal("0.00")
    return -abs(t.amount_eur) if t.type == "income" else abs(t.amount_eur)


def _sum_cost(items: list[TaggedTransaction]) -> Cost:
    """Same rule as the SQL costs: expenses add, refunds subtract, no EUR amount is reported, not zeroed."""
    return Cost(
        total_eur=sum((_signed_eur(t) for t in items), Decimal("0.00")).quantize(Decimal("0.01")),
        transaction_count=len(items),
        unconverted_count=sum(t.amount_eur is None for t in items),
    )


def _add_costs(a: Cost, b: Cost) -> Cost:
    return Cost(
        total_eur=a.total_eur + b.total_eur,
        transaction_count=a.transaction_count + b.transaction_count,
        unconverted_count=a.unconverted_count + b.unconverted_count,
    )


class TransactionLinkService:
    def __init__(self, session: AsyncSession):
        self._repo = TransactionLinkRepository(session)
        self._trip_repo = TripRepository(session)
        self._place_repo = TravelPlaceRepository(session)
        self._leg_repo = LegRepository(session)
        self._stay_repo = StayRepository(session)
        self._visit_repo = VisitRepository(session)
        self._settings = TravelSettingsService(session)
        self._trip_tags = TripDefaultTagService(session)

    async def _require(self, kind: LinkKind, entity_id: int) -> None:
        if not await self._repo.entity_exists(kind, entity_id):
            raise TravelNotFoundError(f"{kind[:-1].capitalize()} {entity_id} not found")

    async def get_linked(self, kind: LinkKind, entity_id: int) -> LinkedTransactions:
        await self._require(kind, entity_id)
        transactions = await self._repo.get_linked(kind, entity_id)
        costs = await self._repo.get_entity_costs(kind, [entity_id])
        logger.debug("Linked transactions listed: kind=%s id=%d count=%d", kind, entity_id, len(transactions))
        return LinkedTransactions(
            transactions=[LinkedTransaction.model_validate(t) for t in transactions],
            cost=_cost(costs.get(entity_id, _NO_COST)),
        )

    async def link(self, kind: LinkKind, entity_id: int, transaction_id: int) -> LinkedTransactions:
        """Idempotent: linking the same transaction twice leaves one link."""
        await self._require(kind, entity_id)
        transaction = await self._repo.get_transaction(transaction_id)
        if transaction is None:
            raise TravelNotFoundError(f"Transaction {transaction_id} not found")
        if transaction.type == "transfer":
            raise TransferNotLinkableError("Transfers can't be linked to a trip")
        await self._repo.link(kind, entity_id, transaction_id)
        logger.info("Transaction linked: kind=%s id=%d transaction_id=%d", kind, entity_id, transaction_id)
        # Where it was spent follows what it pays for: a leg's destination, a stay's or visit's city.
        await self._trip_tags.retag_transaction(transaction_id)
        return await self.get_linked(kind, entity_id)

    async def unlink(self, kind: LinkKind, entity_id: int, transaction_id: int) -> bool:
        await self._require(kind, entity_id)
        removed = await self._repo.unlink(kind, entity_id, transaction_id)
        if removed:
            logger.info("Transaction unlinked: kind=%s id=%d transaction_id=%d", kind, entity_id, transaction_id)
            # Placed again by the links it still has; with none left its tags stay as they are.
            await self._trip_tags.retag_transaction(transaction_id)
        return removed

    async def get_trip_costs(self, trip_id: int) -> TripCosts | None:
        trip = await self._trip_repo.get_trip(trip_id)
        if trip is None:
            return None
        legs = await self._leg_repo.get_legs(trip_id)
        stays = await self._stay_repo.get_stays(trip_id)
        visits = await self._visit_repo.get_trip_visits(trip_id)

        async def per_entity(kind: LinkKind, items: list) -> list[EntityCost]:
            costs = await self._repo.get_entity_costs(kind, [i.id for i in items])
            return [EntityCost(id=i.id, **_cost(costs[i.id]).model_dump()) for i in items if i.id in costs]

        by_kind = await self._repo.get_trip_costs_by_kind(trip_id)
        total = _cost(await self._repo.get_trip_total(trip_id))
        tagged = (await self._tagged(trip)).cost
        return TripCosts(
            total=total,
            tagged=tagged,
            overall=_add_costs(total, tagged),
            by_kind=[KindCost(kind=kind, **_cost(row).model_dump()) for kind, row in by_kind.items()],
            legs=await per_entity("legs", legs),
            stays=await per_entity("stays", stays),
            visits=await per_entity("visits", visits),
        )

    async def get_trip_spends(self, trips: list) -> dict[int, TripSpend]:
        """Trip id -> its spend, for many trips at once: the linked parts in two grouped queries, the tagged part
        per trip (only trips with default tags query it). Same numbers as each trip's Cost card."""
        if not trips:
            return {}
        ids = [t.id for t in trips]
        totals = await self._repo.get_trips_totals(ids)
        kinds = await self._repo.get_trips_costs_by_kind(ids)
        settings = await self._settings.get()
        spends = {}
        for trip in trips:
            linked = _cost(totals.get(trip.id, _NO_COST))
            tagged = (await self._tagged(trip, settings)).cost if trip.default_tag_names else Cost()
            spends[trip.id] = TripSpend(
                linked=linked,
                tagged=tagged,
                overall=_add_costs(linked, tagged),
                by_kind=[KindCost(kind=kind, **_cost(row).model_dump()) for kind, row in kinds.get(trip.id, {}).items()],
            )
        logger.debug("Trip spends: trips=%d", len(spends))
        return spends

    async def _tagged(self, trip, settings=None) -> TaggedTransactions:
        # Tagged charges count from some days before the trip until some days after it (prepaid bookings).
        settings = settings or await self._settings.get()
        found = await self._repo.get_tagged(
            parse_default_tag_names(trip.default_tag_names),
            datetime.combine(trip.start_date - timedelta(days=settings.charge_link_lead_days), time.min),
            datetime.combine(trip.end_date + timedelta(days=settings.charge_link_tail_days + 1), time.min),
        )
        items = [TaggedTransaction(**LinkedTransaction.model_validate(t).model_dump(), linked=linked) for t, linked in found]
        return TaggedTransactions(transactions=items, cost=_sum_cost([i for i in items if not i.linked]))

    async def get_tagged(self, trip_id: int) -> TaggedTransactions | None:
        """Charges carrying the trip's default tags, with the cost of those no leg, stay or visit counts yet."""
        trip = await self._trip_repo.get_trip(trip_id)
        if trip is None:
            return None
        tagged = await self._tagged(trip)
        logger.debug("Tagged transactions: trip_id=%d count=%d", trip_id, len(tagged.transactions))
        return tagged

    async def get_unlinked(self, trip_id: int) -> list[LinkedTransaction] | None:
        """Untagged expenses dated within the trip and not linked to any leg, stay or visit: candidates to tag."""
        trip = await self._trip_repo.get_trip(trip_id)
        if trip is None:
            return None
        found = await self._repo.get_unlinked(
            datetime.combine(trip.start_date, time.min),
            datetime.combine(trip.end_date + timedelta(days=1), time.min),
            parse_default_tag_names(trip.default_tag_names),
        )
        logger.debug("Unlinked transactions: trip_id=%d count=%d", trip_id, len(found))
        return [LinkedTransaction.model_validate(t) for t in found]

    async def get_place_costs(self, place_id: int) -> PlaceCosts | None:
        if await self._place_repo.get_place(place_id) is None:
            return None
        visits = await self._visit_repo.get_place_visits(place_id)
        per_visit = await self._repo.get_entity_costs("visits", [v.id for v in visits])
        return PlaceCosts(
            total=_cost(await self._repo.get_place_total(place_id)),
            visits=[EntityCost(id=v.id, **_cost(per_visit[v.id]).model_dump()) for v in visits if v.id in per_visit],
        )

    async def get_trip_charges(self, trip_id: int, part: ChargePart, kind: str | None = None) -> LinkedTransactions | None:
        """The transactions behind a trip cost figure: `linked` (optionally one breakdown kind), `tagged` (tagged
        and not linked) or `overall` (both). Each transaction once, so the list adds up to the figure."""
        trip = await self._trip_repo.get_trip(trip_id)
        if trip is None:
            return None
        ids: set[int] = set()
        if part in ("linked", "overall"):
            ids |= await self._repo.get_trip_linked_ids(trip_id, kind)
        if part in ("tagged", "overall") and kind is None:
            ids |= {t.id for t in (await self._tagged(trip)).transactions if not t.linked}
        return await self.charges_for(ids)

    async def get_place_charges(self, place_id: int) -> LinkedTransactions | None:
        if await self._place_repo.get_place(place_id) is None:
            return None
        return await self.charges_for(await self._repo.get_place_linked_ids([place_id]))

    async def charges_for(self, ids: set[int]) -> LinkedTransactions:
        """The transactions with these ids and what they add up to (the same rule as every other cost)."""
        transactions = await self._repo.get_transactions(ids)
        logger.debug("Charges listed: count=%d", len(transactions))
        return LinkedTransactions(
            transactions=[LinkedTransaction.model_validate(t) for t in transactions],
            cost=_cost(await self._repo.get_cost(ids)),
        )
