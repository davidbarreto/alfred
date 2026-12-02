"""Finance tags stamped on expenses: a trip's (`trips.default_tag_names`) on the days within it, and a city's (its
name, lowercase, plus its `default_tag_names`) on the days of a stay there, check-in to check-out day.

A city is never stamped on a day the user lived there (`location.residences`), nor when it is the Home place's city.
"""
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.tags.repository import TagRepository
from app.features.finance.transactions.tables import Transaction
from app.features.location.cities.tables import City
from app.features.location.countries.tables import Country
from app.features.location.places.repository import PlaceRepository
from app.features.location.residences.periods import Period, lived_on
from app.features.location.residences.repository import ResidenceRepository
from app.features.travel.errors import TravelNotFoundError
from app.features.travel.stays.repository import StayRepository
from app.features.travel.stays.tables import Stay
from app.features.travel.transaction_links.repository import TransactionLinkRepository
from app.features.travel.trips.repository import TripRepository
from app.features.travel.zones import to_local
from app.shared.utils.tags import normalize_tag_name, plain_tag_name

logger = logging.getLogger(__name__)

# Only spending is stamped: a refund or a transfer inside a trip is not a trip expense by itself.
TAGGED_TYPE = "expense"
# A charge on a day shared by two stay cities, when nothing says which: for the user to settle by hand.
PENDING_CITY_TAG = "pending-city"


def parse_default_tag_names(text: str | None) -> list[str]:
    """Split on commas into normalized (trimmed, lowercase) tag names, dropping empties and duplicates."""
    names: list[str] = []
    seen: set[str] = set()
    for part in (text or "").split(","):
        name = normalize_tag_name(part)
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _name_then_extras(name: str, extras: str | None) -> list[str]:
    plain = plain_tag_name(name)
    return ([plain] if plain else []) + [n for n in parse_default_tag_names(extras) if n != plain]


def city_tag_names(city: City) -> list[str]:
    """What a charge in the city carries: its name (lowercase, no accents), then its extra tags (`default_tag_names`)."""
    return _name_then_extras(city.name, city.default_tag_names)


def country_tag_names(country: Country | None) -> list[str]:
    """What a charge in the country carries: its name (lowercase, no accents), then its extra tags ("uk")."""
    return _name_then_extras(country.name, country.default_tag_names) if country is not None else []


def city_tag_groups(city: City) -> list[list[str]]:
    """The tag sets that count a charge for the city's spend: its name tag. Extra tags only describe the charge."""
    name = plain_tag_name(city.name)
    return [[name]] if name else []


def country_tag_groups(country: Country, cities: list[City]) -> list[list[str]]:
    """The tag sets that count a charge for the country's spend: its name tag or one of its cities' name tags."""
    name = plain_tag_name(country.name)
    return ([[name]] if name else []) + [g for c in cities for g in city_tag_groups(c)]


@dataclass(frozen=True)
class CityTags:
    """Where a charge happened, as tags: the city's tags plus its country's."""
    city_id: int
    plain_name: str
    names: tuple[str, ...]
    country: tuple[str, ...]
    # Older spellings to clear when retagging (the name and country with accents).
    stale: tuple[str, ...] = ()

    @property
    def all_names(self) -> list[str]:
        return list(self.names) + [n for n in self.country if n not in self.names]


def city_tags(city: City) -> CityTags:
    country = getattr(city, "country", None)
    stale = {normalize_tag_name(city.name)} | ({normalize_tag_name(country.name)} if country is not None else set())
    tags = CityTags(city.id, plain_tag_name(city.name), tuple(city_tag_names(city)), tuple(country_tag_names(country)))
    return CityTags(tags.city_id, tags.plain_name, tags.names, tags.country, tuple(sorted(stale - set(tags.all_names))))


@dataclass(frozen=True)
class TripTagWindow:
    start: date
    end: date
    names: list[str]
    # Days inside [start, end] that get nothing (a city's days lived there).
    skip: frozenset[date] = field(default_factory=frozenset)

    def days(self) -> list[date]:
        return [d for d in (self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1)) if d not in self.skip]


@dataclass(frozen=True)
class StayWindow:
    """The days of a stay (local check-in to check-out date) and the city they place a charge in."""
    start: date
    end: date
    city: CityTags
    skip: frozenset[date] = field(default_factory=frozenset)

    def covers(self, day: date) -> bool:
        return self.start <= day <= self.end and day not in self.skip


def stay_window(stay: Stay, lived: list[Period], home_city_id: int | None) -> StayWindow | None:
    """The stay's days, without the days lived in its city; none for the home city or a city with no tags."""
    city = stay.place.city
    tags = city_tags(city)
    if not tags.names or city.id == home_city_id:
        return None
    start, end = to_local(stay.check_in_at, stay.timezone).date(), to_local(stay.check_out_at, stay.timezone).date()
    days = TripTagWindow(start, end, []).days()
    skip = frozenset(d for d in days if lived_on(d, lived))
    return StayWindow(start, end, tags, skip) if len(skip) < len(days) else None


def _names_town(text: str, plain_name: str) -> bool:
    return bool(plain_name) and re.search(rf"\b{re.escape(plain_name)}\b", plain_tag_name(text)) is not None


def _dedupe(names: list[str]) -> list[str]:
    seen: set[str] = set()
    return [n for n in names if not (n.lower() in seen or seen.add(n.lower()))]


class TripTagWindows:
    """The default tags of every trip and the stays around a date range, loaded once and queried per transaction.

    A charge gets every covering trip's default tags plus one place (`where`): a city and its country, or
    `pending-city` when two cities share the day and nothing says which one it was."""

    def __init__(self, windows: list[TripTagWindow], stays: list[StayWindow] | None = None):
        self._windows = windows
        self._stays = stays or []

    def trip_names(self, day: date) -> list[str]:
        return _dedupe([n for w in self._windows if w.start <= day <= w.end and day not in w.skip for n in w.names])

    def where(
        self, day: date, text: str | None = None, linked: list[CityTags | None] | None = None,
        current: set[str] | None = None,
    ) -> list[str]:
        """The place tags of a charge on `day`, from the first rule that settles it: the city of what it is linked to
        (a leg's destination, a stay's or visit's place; None is the home city: no place), the only stay city that
        day, the stay city the bank text names, the one stay city it already carries (`current`, a choice made by
        hand), else `pending-city` (plus the country when both cities share it)."""
        if linked:
            cities = {c.city_id if c else None: c for c in linked}
            if len(cities) == 1:
                only = next(iter(cities.values()))
                return only.all_names if only else []
        candidates = list({s.city.city_id: s.city for s in self._stays if s.covers(day)}.values())
        if not candidates:
            return []
        if len(candidates) == 1:
            return candidates[0].all_names
        named = [c for c in candidates if text and _names_town(text, c.plain_name)]
        if len(named) == 1:
            return named[0].all_names
        if current is not None and PENDING_CITY_TAG not in current:
            chosen = [c for c in candidates if c.names[0] in current]
            if len(chosen) == 1:
                return chosen[0].all_names
        countries = {c.country for c in candidates}
        return [PENDING_CITY_TAG] + (list(countries.pop()) if len(countries) == 1 else [])

    def place_vocabulary(self, extra: list[CityTags | None] = ()) -> set[str]:
        """Every place tag these windows (and `extra` cities) can stamp, old spellings included: what a retag may
        take off a charge."""
        vocabulary = {PENDING_CITY_TAG}
        for city in [s.city for s in self._stays] + [c for c in extra if c]:
            vocabulary |= set(city.all_names) | set(city.stale)
        return vocabulary

    def names_for(self, day: date, transaction_type: str, text: str | None = None) -> list[str]:
        if transaction_type != TAGGED_TYPE:
            return []
        return _dedupe(self.trip_names(day) + self.where(day, text))


class TripDefaultTagService:
    def __init__(self, session: AsyncSession):
        self._session = session
        self._trip_repo = TripRepository(session)
        self._stay_repo = StayRepository(session)
        self._tag_repo = TagRepository(session)
        self._link_repo = TransactionLinkRepository(session)
        self._residence_repo = ResidenceRepository(session)
        self._place_repo = PlaceRepository(session)

    async def _stay_windows(self, stays: list[Stay]) -> list[StayWindow]:
        if not stays:
            return []
        lived: dict[int, list[Period]] = {}
        for row in await self._residence_repo.get_all():
            lived.setdefault(row.city_id, []).append(row)
        home_city_id = await self._home_city_id()
        return [w for s in stays if (w := stay_window(s, lived.get(s.place.city_id, []), home_city_id))]

    async def _home_city_id(self) -> int | None:
        home = await self._place_repo.get_home()
        return home.city_id if home else None

    async def windows_for(self, first: date, last: date) -> TripTagWindows:
        trips = await self._trip_repo.get_trips_in_window(first, last)
        # Stays are stored in UTC: a day of margin either side catches every local date, the windows do the rest.
        stays = await self._stay_repo.get_stays_between(
            datetime.combine(first - timedelta(days=1), time.min, timezone.utc),
            datetime.combine(last + timedelta(days=2), time.min, timezone.utc),
        )
        return TripTagWindows(
            [TripTagWindow(t.start_date, t.end_date, names) for t in trips if (names := parse_default_tag_names(t.default_tag_names))],
            await self._stay_windows(stays),
        )

    async def names_for(self, day: date, transaction_type: str, text: str | None = None) -> list[str]:
        return (await self.windows_for(day, day)).names_for(day, transaction_type, text)

    async def _retag(self, transactions: list[Transaction], windows: TripTagWindows, keep_choice: bool) -> tuple[list[str], int]:
        """Give each expense the trip tags of its day and exactly one place (see `TripTagWindows.where`), taking off
        place tags that no longer apply. Other tags are left alone. Returns every name the expenses should carry
        (stamped now or already there) and the rows added."""
        home_city_id = await self._home_city_id()
        linked = await self._link_repo.get_linked_cities([t.id for t in transactions])
        plans: list[tuple[Transaction, list[str], set[str]]] = []
        for txn in transactions:
            cities = [None if c is None or c.id == home_city_id else city_tags(c) for c in linked.get(txn.id, [])]
            current = {t.name.lower() for t in txn.tags}
            day = txn.date.date()
            text = " ".join(p for p in (txn.bank_description, txn.description, txn.merchant) if p)
            wanted = _dedupe(windows.trip_names(day) + windows.where(day, text, cities, current if keep_choice else None))
            drop = (windows.place_vocabulary(cities) - {n.lower() for n in wanted}) & current
            plans.append((txn, wanted, drop))
        tags = {t.name.lower(): t for t in await self._tag_repo.resolve_tags(_dedupe([n for _, w, _ in plans for n in w]))}
        await self._session.flush()
        names = _dedupe([n for _, wanted, _ in plans for n in wanted])
        added = removed = 0
        for txn, wanted, drop in plans:
            have = {t.name.lower() for t in txn.tags}
            missing = [tags[n.lower()] for n in wanted if n.lower() not in have]
            if not missing and not drop:
                continue
            txn.tags = [t for t in txn.tags if t.name.lower() not in drop] + missing
            added += len(missing)
            removed += len(drop)
        await self._session.commit()
        if added or removed:
            logger.info("Trip tags retagged: transactions=%d added=%d removed=%d", len(transactions), added, removed)
        return names, added

    async def _retag_days(self, first: date, last: date, keep_choice: bool) -> tuple[list[str], int]:
        windows = await self.windows_for(first, last)
        transactions = await self._link_repo.get_expenses_between(
            datetime.combine(first, time.min), datetime.combine(last + timedelta(days=1), time.min),
        )
        return await self._retag(transactions, windows, keep_choice)

    async def apply_to_existing(self, trip_id: int) -> tuple[list[str], int]:
        """Retag the expenses on the trip's days and its stays' days (a hand-picked city on a shared day is kept);
        returns the tag names stamped and how many transaction-tag rows were added."""
        trip = await self._trip_repo.get_trip(trip_id)
        if trip is None:
            raise TravelNotFoundError(f"Trip {trip_id} not found")
        days = [trip.start_date, trip.end_date] + [
            d for w in await self._stay_windows(await self._stay_repo.get_stays(trip_id)) for d in (w.start, w.end)
        ]
        names, added = await self._retag_days(min(days), max(days), keep_choice=True)
        logger.info("Trip default tags applied: trip_id=%d tags=%d added=%d", trip_id, len(names), added)
        return names, added

    async def apply_to_stay(self, stay: Stay) -> int:
        """Retag the expenses on a new or changed stay's days. A day it now shares with another city goes back to
        `pending-city` unless a link or the bank text settles it."""
        start, end = to_local(stay.check_in_at, stay.timezone).date(), to_local(stay.check_out_at, stay.timezone).date()
        names, added = await self._retag_days(start, end, keep_choice=False)
        if names:
            logger.info("Stay city tags applied: stay_id=%d tags=%d added=%d", stay.id, len(names), added)
        return added

    async def retag_transaction(self, transaction_id: int) -> None:
        """Place a linked or unlinked expense again (after a link change): its link decides, else its day."""
        txn = await self._link_repo.get_expense(transaction_id)
        if txn is None:
            return
        day = txn.date.date()
        await self._retag([txn], await self.windows_for(day, day), keep_choice=True)
