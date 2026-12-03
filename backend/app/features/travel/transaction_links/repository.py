from datetime import datetime
from decimal import Decimal

from sqlalchemy import Date, Select, cast, case, exists, func, literal, select, tuple_, union
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.features.finance.tags.tables import FinanceTag, transactions_tags
from app.features.finance.transactions.tables import Transaction
from app.features.location.cities.tables import City
from app.features.travel.legs.tables import Leg
from app.features.location.places.tables import Place
from app.features.travel.stays.tables import Stay
from app.features.travel.transaction_links.tables import LINK_TABLES, legs_transactions, stays_transactions, visits_transactions
from app.features.travel.trips.tables import Trip
from app.features.travel.visits.tables import Visit

_ENTITIES = {"legs": Leg, "stays": Stay, "visits": Visit}


def _signed_eur():
    """Expenses add to a cost, refunds (income) take away from it."""
    magnitude = func.abs(Transaction.amount_eur)
    return case((Transaction.type == "income", -magnitude), else_=magnitude)


def _sum_columns():
    return (
        func.coalesce(func.sum(_signed_eur()), 0),
        func.count(),
        func.count().filter(Transaction.amount_eur.is_(None)),
    )


def _row_to_cost(total, count, unconverted) -> tuple[Decimal, int, int]:
    return Decimal(total or 0).quantize(Decimal("0.01")), int(count), int(unconverted)


def _carrying_all(lowered: list[str]):
    """Ids of the transactions that carry every one of the (lowercase) tag names."""
    names = sorted(set(lowered))
    return (
        select(transactions_tags.c.transaction_id)
        .join(FinanceTag, FinanceTag.id == transactions_tags.c.tag_id)
        .where(func.lower(FinanceTag.name).in_(names))
        .group_by(transactions_tags.c.transaction_id)
        .having(func.count(func.distinct(func.lower(FinanceTag.name))) == len(names))
    )


def charge_key_sql(length: int):
    """`default_tags.charge_key` in SQL, over the bank text, else the merchant, else the description."""
    text = func.coalesce(
        func.nullif(Transaction.bank_description, ""), func.nullif(Transaction.merchant, ""),
        func.nullif(Transaction.description, ""), "",
    )
    cleaned = func.regexp_replace(func.regexp_replace(func.lower(text), "[0-9*]+", "", "g"), r"\s+", " ", "g")
    return func.left(func.btrim(cleaned, " "), length)


class TransactionLinkRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def entity_exists(self, kind: str, entity_id: int) -> bool:
        return await self._session.get(_ENTITIES[kind], entity_id) is not None

    async def get_transaction(self, transaction_id: int) -> Transaction | None:
        return await self._session.get(Transaction, transaction_id)

    async def link(self, kind: str, entity_id: int, transaction_id: int) -> None:
        table, column = LINK_TABLES[kind]
        stmt = pg_insert(table).values({column: entity_id, "transaction_id": transaction_id}).on_conflict_do_nothing()
        await self._session.execute(stmt)
        await self._session.commit()

    async def unlink(self, kind: str, entity_id: int, transaction_id: int) -> bool:
        table, column = LINK_TABLES[kind]
        result = await self._session.execute(
            table.delete().where(table.c[column] == entity_id, table.c.transaction_id == transaction_id)
        )
        await self._session.commit()
        return result.rowcount > 0

    async def get_linked(self, kind: str, entity_id: int) -> list[Transaction]:
        table, column = LINK_TABLES[kind]
        stmt = (
            select(Transaction)
            .join(table, table.c.transaction_id == Transaction.id)
            .where(table.c[column] == entity_id)
            .order_by(Transaction.date, Transaction.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def get_entity_costs(self, kind: str, entity_ids: list[int]) -> dict[int, tuple[Decimal, int, int]]:
        if not entity_ids:
            return {}
        table, column = LINK_TABLES[kind]
        stmt = (
            select(table.c[column], *_sum_columns())
            .select_from(table.join(Transaction, Transaction.id == table.c.transaction_id))
            .where(table.c[column].in_(entity_ids))
            .group_by(table.c[column])
        )
        return {row[0]: _row_to_cost(*row[1:]) for row in (await self._session.execute(stmt)).all()}

    async def get_linked_ids(self, kind: str, entity_ids: list[int]) -> set[int]:
        """Which of these legs, stays or visits have at least one linked transaction."""
        if not entity_ids:
            return set()
        table, column = LINK_TABLES[kind]
        stmt = select(table.c[column]).where(table.c[column].in_(entity_ids)).distinct()
        return set((await self._session.scalars(stmt)).all())

    def _trips_transaction_ids(self, trip_ids: list[int]):
        """(trip id, transaction id) for every transaction linked anywhere in the trips, each pair once."""
        return union(
            select(Leg.trip_id.label("trip_id"), legs_transactions.c.transaction_id.label("transaction_id"))
            .join(Leg, Leg.id == legs_transactions.c.leg_id).where(Leg.trip_id.in_(trip_ids)),
            select(Stay.trip_id.label("trip_id"), stays_transactions.c.transaction_id.label("transaction_id"))
            .join(Stay, Stay.id == stays_transactions.c.stay_id).where(Stay.trip_id.in_(trip_ids)),
            select(Visit.trip_id.label("trip_id"), visits_transactions.c.transaction_id.label("transaction_id"))
            .join(Visit, Visit.id == visits_transactions.c.visit_id).where(Visit.trip_id.in_(trip_ids)),
        ).subquery()

    def _trip_transaction_ids(self, trip_id: int) -> Select:
        """Distinct transactions linked anywhere in a trip."""
        rows = self._trips_transaction_ids([trip_id])
        return select(rows.c.transaction_id)

    async def get_trip_total(self, trip_id: int) -> tuple[Decimal, int, int]:
        ids = self._trip_transaction_ids(trip_id).subquery()
        stmt = select(*_sum_columns()).select_from(Transaction).where(Transaction.id.in_(select(ids.c.transaction_id)))
        return _row_to_cost(*(await self._session.execute(stmt)).one())

    async def get_trips_totals(self, trip_ids: list[int]) -> dict[int, tuple[Decimal, int, int]]:
        """Trip id -> its linked cost (each transaction once per trip); trips with no linked charge are left out."""
        if not trip_ids:
            return {}
        rows = self._trips_transaction_ids(trip_ids)
        stmt = (
            select(rows.c.trip_id, *_sum_columns())
            .select_from(rows.join(Transaction, Transaction.id == rows.c.transaction_id))
            .group_by(rows.c.trip_id)
        )
        return {row[0]: _row_to_cost(*row[1:]) for row in (await self._session.execute(stmt)).all()}

    def _trips_kind_rows(self, trip_ids: list[int]):
        """(trip id, kind, transaction id) for every link in the trips: legs by mode, stays as lodging, visits by
        place kind."""
        return union(
            select(Leg.trip_id.label("trip_id"), Leg.mode.label("kind"), legs_transactions.c.transaction_id.label("transaction_id"))
            .join(Leg, Leg.id == legs_transactions.c.leg_id).where(Leg.trip_id.in_(trip_ids)),
            select(Stay.trip_id.label("trip_id"), literal("lodging").label("kind"), stays_transactions.c.transaction_id.label("transaction_id"))
            .join(Stay, Stay.id == stays_transactions.c.stay_id).where(Stay.trip_id.in_(trip_ids)),
            select(Visit.trip_id.label("trip_id"), Place.kind.label("kind"), visits_transactions.c.transaction_id.label("transaction_id"))
            .join(Visit, Visit.id == visits_transactions.c.visit_id)
            .join(Place, Place.id == Visit.place_id).where(Visit.trip_id.in_(trip_ids)),
        ).subquery()

    def _trip_kind_rows(self, trip_id: int):
        """(kind, transaction_id) for every link in a trip."""
        rows = self._trips_kind_rows([trip_id])
        return select(rows.c.kind, rows.c.transaction_id).subquery()

    async def get_trip_costs_by_kind(self, trip_id: int) -> dict[str, tuple[Decimal, int, int]]:
        kinds = self._trip_kind_rows(trip_id)
        stmt = (
            select(kinds.c.kind, *_sum_columns())
            .select_from(kinds.join(Transaction, Transaction.id == kinds.c.transaction_id))
            .group_by(kinds.c.kind)
            .order_by(kinds.c.kind)
        )
        return {row[0]: _row_to_cost(*row[1:]) for row in (await self._session.execute(stmt)).all()}

    async def get_trips_costs_by_kind(self, trip_ids: list[int]) -> dict[int, dict[str, tuple[Decimal, int, int]]]:
        """Trip id -> kind -> linked cost, by the same rule as `get_trip_costs_by_kind`."""
        if not trip_ids:
            return {}
        kinds = self._trips_kind_rows(trip_ids)
        stmt = (
            select(kinds.c.trip_id, kinds.c.kind, *_sum_columns())
            .select_from(kinds.join(Transaction, Transaction.id == kinds.c.transaction_id))
            .group_by(kinds.c.trip_id, kinds.c.kind)
            .order_by(kinds.c.trip_id, kinds.c.kind)
        )
        found: dict[int, dict[str, tuple[Decimal, int, int]]] = {}
        for row in (await self._session.execute(stmt)).all():
            found.setdefault(row[0], {})[row[1]] = _row_to_cost(*row[2:])
        return found

    async def get_trip_linked_ids(self, trip_id: int, kind: str | None = None) -> set[int]:
        """Transactions linked anywhere in a trip, or only under one kind of the cost breakdown."""
        if kind is None:
            return set((await self._session.scalars(select(self._trip_transaction_ids(trip_id).subquery().c.transaction_id))).all())
        kinds = self._trip_kind_rows(trip_id)
        return set((await self._session.scalars(select(kinds.c.transaction_id).where(kinds.c.kind == kind))).all())

    async def get_transactions(self, transaction_ids: set[int]) -> list[Transaction]:
        if not transaction_ids:
            return []
        stmt = select(Transaction).where(Transaction.id.in_(sorted(transaction_ids))).order_by(Transaction.date, Transaction.id)
        return list((await self._session.scalars(stmt)).all())

    async def get_place_total(self, place_id: int) -> tuple[Decimal, int, int]:
        ids = union(
            select(visits_transactions.c.transaction_id)
            .join(Visit, Visit.id == visits_transactions.c.visit_id).where(Visit.place_id == place_id),
            select(stays_transactions.c.transaction_id)
            .join(Stay, Stay.id == stays_transactions.c.stay_id).where(Stay.place_id == place_id),
        ).subquery()
        stmt = select(*_sum_columns()).select_from(Transaction).where(Transaction.id.in_(select(ids.c.transaction_id)))
        return _row_to_cost(*(await self._session.execute(stmt)).one())

    async def get_place_linked_ids(self, place_ids: list[int]) -> set[int]:
        """Transactions linked to a stay or visit at any of the places."""
        if not place_ids:
            return set()
        ids = union(
            select(visits_transactions.c.transaction_id)
            .join(Visit, Visit.id == visits_transactions.c.visit_id).where(Visit.place_id.in_(place_ids)),
            select(stays_transactions.c.transaction_id)
            .join(Stay, Stay.id == stays_transactions.c.stay_id).where(Stay.place_id.in_(place_ids)),
        )
        return set((await self._session.scalars(select(ids.subquery().c.transaction_id))).all())

    async def get_unlinked_tagged_ids(self, tag_names: list[str]) -> set[int]:
        """Expenses and income carrying all the tags, whenever dated, that no leg, stay or visit is linked to."""
        lowered = [n.lower() for n in tag_names]
        if not lowered:
            return set()
        linked = union(
            select(legs_transactions.c.transaction_id),
            select(stays_transactions.c.transaction_id),
            select(visits_transactions.c.transaction_id),
        ).subquery()
        stmt = select(Transaction.id).where(
            Transaction.type.in_(("expense", "income")),
            Transaction.id.in_(_carrying_all(lowered)),
            Transaction.id.not_in(select(linked.c.transaction_id)),
        )
        return set((await self._session.scalars(stmt)).all())

    async def get_cost(self, transaction_ids: set[int]) -> tuple[Decimal, int, int]:
        if not transaction_ids:
            return _row_to_cost(0, 0, 0)
        stmt = select(*_sum_columns()).select_from(Transaction).where(Transaction.id.in_(sorted(transaction_ids)))
        return _row_to_cost(*(await self._session.execute(stmt)).one())

    async def get_unlinked(self, start: datetime, end: datetime, tag_names: list[str]) -> list[Transaction]:
        """Expenses dated in [start, end) that do not carry all the tags and that no leg, stay or visit is
        linked to: the ones to tag or link by hand. Tagged charges are listed apart (`get_tagged`)."""
        linked = union(
            select(legs_transactions.c.transaction_id),
            select(stays_transactions.c.transaction_id),
            select(visits_transactions.c.transaction_id),
        ).subquery()
        lowered = [n.lower() for n in tag_names]
        conditions = [
            Transaction.type == "expense",
            Transaction.date >= start,
            Transaction.date < end,
            Transaction.id.not_in(select(linked.c.transaction_id)),
        ]
        if lowered:
            conditions.append(
                Transaction.id.not_in(_carrying_all(lowered))
            )
        stmt = select(Transaction).where(*conditions).order_by(Transaction.date, Transaction.id)
        return list((await self._session.scalars(stmt)).all())

    async def get_tagged(self, tag_names: list[str], start: datetime, end: datetime) -> list[tuple[Transaction, bool]]:
        """Expenses and income dated in [start, end) carrying all the tags, each with whether a leg, stay or
        visit is linked to it. Transfers are never a trip cost."""
        lowered = [n.lower() for n in tag_names]
        if not lowered:
            return []
        linked = union(
            select(legs_transactions.c.transaction_id),
            select(stays_transactions.c.transaction_id),
            select(visits_transactions.c.transaction_id),
        ).subquery()
        stmt = (
            select(Transaction, Transaction.id.in_(select(linked.c.transaction_id)))
            .where(
                Transaction.type.in_(("expense", "income")),
                Transaction.date >= start,
                Transaction.date < end,
                Transaction.id.in_(_carrying_all(lowered)),
            )
            .order_by(Transaction.date, Transaction.id)
        )
        return [(row[0], bool(row[1])) for row in (await self._session.execute(stmt)).all()]

    async def get_expenses_between(self, start: datetime, end: datetime) -> list[Transaction]:
        """Expenses dated in [start, end), with their tags loaded."""
        stmt = (
            select(Transaction).options(selectinload(Transaction.tags), selectinload(Transaction.category))
            .where(Transaction.type == "expense", Transaction.date >= start, Transaction.date < end)
            .order_by(Transaction.date, Transaction.id)
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_expense(self, transaction_id: int) -> Transaction | None:
        stmt = select(Transaction).options(selectinload(Transaction.tags), selectinload(Transaction.category)).where(
            Transaction.id == transaction_id, Transaction.type == "expense",
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_linked_cities(self, transaction_ids: list[int]) -> dict[int, list[City | None]]:
        """The city of everything each transaction is linked to: a leg's destination (None when it has no city), a
        stay's or a visit's place."""
        if not transaction_ids:
            return {}
        legs, stays, visits = legs_transactions, stays_transactions, visits_transactions
        rows = [
            *(await self._session.execute(
                select(legs.c.transaction_id, Leg.destination_city_id).join(Leg, Leg.id == legs.c.leg_id)
                .where(legs.c.transaction_id.in_(transaction_ids))
            )).all(),
            *(await self._session.execute(
                select(stays.c.transaction_id, Place.city_id).join(Stay, Stay.id == stays.c.stay_id)
                .join(Place, Place.id == Stay.place_id).where(stays.c.transaction_id.in_(transaction_ids))
            )).all(),
            *(await self._session.execute(
                select(visits.c.transaction_id, Place.city_id).join(Visit, Visit.id == visits.c.visit_id)
                .join(Place, Place.id == Visit.place_id).where(visits.c.transaction_id.in_(transaction_ids))
            )).all(),
        ]
        ids = {city_id for _, city_id in rows if city_id is not None}
        cities = {c.id: c for c in (await self._session.execute(select(City).where(City.id.in_(ids)))).scalars().all()} if ids else {}
        found: dict[int, list[City | None]] = {}
        for transaction_id, city_id in rows:
            found.setdefault(transaction_id, []).append(cities.get(city_id) if city_id is not None else None)
        return found

    async def get_expenses(self, transaction_ids: set[int]) -> list[Transaction]:
        """These expenses, with their tags loaded."""
        if not transaction_ids:
            return []
        stmt = (
            select(Transaction).options(selectinload(Transaction.tags), selectinload(Transaction.category))
            .where(Transaction.id.in_(sorted(transaction_ids)), Transaction.type == "expense")
            .order_by(Transaction.date, Transaction.id)
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_linked_trip_ids(self, transaction_id: int) -> set[int]:
        """The trips of the legs, stays and visits a transaction is linked to."""
        ids = union(
            select(Leg.trip_id.label("trip_id")).join(legs_transactions, legs_transactions.c.leg_id == Leg.id)
            .where(legs_transactions.c.transaction_id == transaction_id),
            select(Stay.trip_id.label("trip_id")).join(stays_transactions, stays_transactions.c.stay_id == Stay.id)
            .where(stays_transactions.c.transaction_id == transaction_id),
            select(Visit.trip_id.label("trip_id")).join(visits_transactions, visits_transactions.c.visit_id == Visit.id)
            .where(visits_transactions.c.transaction_id == transaction_id),
        ).subquery()
        return {i for i in (await self._session.scalars(select(ids.c.trip_id))).all() if i is not None}

    async def count_home_repeats(self, charges: list[tuple[str, str]], key_length: int, margin_days: int) -> dict[tuple[str, str], int]:
        """(charge key, currency) -> how many expenses with that key and currency are dated away from every trip
        (more than `margin_days` before its start or after its end)."""
        if not charges:
            return {}
        key = charge_key_sql(key_length)
        day = cast(Transaction.date, Date)
        near_trip = exists(select(Trip.id).where(
            day >= Trip.start_date - margin_days, day <= Trip.end_date + margin_days,
        ))
        stmt = (
            select(key, Transaction.currency, func.count())
            .where(Transaction.type == "expense", tuple_(key, Transaction.currency).in_(charges), ~near_trip)
            .group_by(key, Transaction.currency)
        )
        return {(row[0], row[1]): int(row[2]) for row in (await self._session.execute(stmt)).all()}
