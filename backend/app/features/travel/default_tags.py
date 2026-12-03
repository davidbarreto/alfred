"""Finance tags for trip expenses: a trip's (`trips.default_tag_names`) and one place, a city (its name, lowercase,
plus its `default_tag_names`) and its country.

Nothing is guessed. The trip's *Apply trip tags* lists every expense in its dates (widened by a few days on request),
all marked, each with a place the user can change; an import row and a manual expense on a trip day are offered the
trip tags, ticked; a link to a leg, stay or visit adds its trip's tags and city. Whenever the place is not certain
(two stay cities that day, links to two cities) the charge gets `trip-review` instead, for the user to settle.

A city is never stamped on a day the user lived there (`location.residences`), nor when it is the Home place's city.
"""
import logging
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
from app.features.travel.transaction_links.schemas import (
    ApplyTripTagsItem, ApplyTripTagsResult, TripTagCandidate, TripTagCity, TripTagPreview,
)
from app.features.travel.trips.repository import TripRepository
from app.features.travel.zones import to_local
from app.shared.utils.tags import normalize_tag_name, plain_tag_name

logger = logging.getLogger(__name__)

# Only spending is offered trip tags: a refund or a transfer inside a trip is not a trip expense by itself.
TAGGED_TYPE = "expense"
# The one tag for "not sure": the place (or, for past trips, the charge itself) is for the user to settle.
TRIP_REVIEW_TAG = "trip-review"
# The tag older versions used for an unsettled place: cleared like any other place tag.
_OLD_PENDING_TAG = "pending-city"
# How far *Apply trip tags* may widen the trip's dates, each side.
MAX_EXTRA_DAYS = 31
# A row's place in *Apply trip tags*: a city id, no place, or `trip-review`.
PLACE_NONE = "none"
PLACE_REVIEW = "review"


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


def _dedupe(names: list[str]) -> list[str]:
    seen: set[str] = set()
    return [n for n in names if not (n.lower() in seen or seen.add(n.lower()))]


class TripTagWindows:
    """The default tags of every trip and the stays around a date range, loaded once and queried per transaction."""

    def __init__(self, windows: list[TripTagWindow], stays: list[StayWindow] | None = None):
        self._windows = windows
        self._stays = stays or []

    def trip_names(self, day: date) -> list[str]:
        return _dedupe([n for w in self._windows if w.start <= day <= w.end and day not in w.skip for n in w.names])

    def stay_cities(self, day: date) -> list[CityTags]:
        return list({s.city.city_id: s.city for s in self._stays if s.covers(day)}.values())

    def where(self, day: date, linked: list[CityTags | None] | None = None) -> list[str]:
        """The place tags of a charge on `day`: the city of what it is linked to (a leg's destination, a stay's or
        visit's place; None is the home city: no place), else the only stay city that day, else nothing. Links to two
        cities, or two stay cities on the day, are not certain: `trip-review`."""
        if linked:
            cities = {c.city_id if c else None: c for c in linked}
            if len(cities) > 1:
                return [TRIP_REVIEW_TAG]
            only = next(iter(cities.values()))
            return only.all_names if only else []
        candidates = self.stay_cities(day)
        if len(candidates) > 1:
            return [TRIP_REVIEW_TAG]
        return candidates[0].all_names if candidates else []

    def place_vocabulary(self, extra: list[CityTags | None] = ()) -> set[str]:
        """Every place tag these windows (and `extra` cities) can stamp, old spellings included: what a retag may
        take off a charge."""
        vocabulary = {TRIP_REVIEW_TAG, _OLD_PENDING_TAG}
        for city in [s.city for s in self._stays] + [c for c in extra if c]:
            vocabulary |= set(city.all_names) | set(city.stale)
        return vocabulary

    def names_for(self, day: date, transaction_type: str) -> list[str]:
        """The trip tags and place an expense on `day` is offered (an import row, a manual expense)."""
        if transaction_type != TAGGED_TYPE:
            return []
        names = self.trip_names(day)
        return _dedupe(names + self.where(day)) if names else []


def charge_text(txn: Transaction) -> str:
    """The text that names a charge's merchant: the bank's, else the merchant, else the description."""
    return txn.bank_description or txn.merchant or txn.description or ""


def _current(txn: Transaction) -> set[str]:
    return {t.name.lower() for t in txn.tags}


@dataclass
class _Row:
    txn: Transaction
    place: str
    """The place the row starts with: a city id (as text), `none` or `review`."""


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

    async def names_for(self, day: date, transaction_type: str) -> list[str]:
        return (await self.windows_for(day, day)).names_for(day, transaction_type)

    async def suggest(self, days: list[tuple[date, str]]) -> list[list[str]]:
        """For each (day, type), the trip tags and place it is offered; empty when no trip covers it."""
        expense_days = [d for d, kind in days if kind == TAGGED_TYPE]
        if not expense_days:
            return [[] for _ in days]
        windows = await self.windows_for(min(expense_days), max(expense_days))
        return [windows.names_for(d, kind) for d, kind in days]

    async def _linked_city_tags(self, transaction_ids: list[int]) -> dict[int, list[CityTags | None]]:
        home_city_id = await self._home_city_id()
        linked = await self._link_repo.get_linked_cities(transaction_ids)
        return {
            tid: [None if c is None or c.id == home_city_id else city_tags(c) for c in cities]
            for tid, cities in linked.items()
        }

    async def _trip_rows(
        self, trip_id: int, before: int, after: int,
    ) -> tuple[list[str], date, date, dict[str, CityTags], set[str], list[_Row]]:
        """The trip's tags, the listed dates, the cities a row may be placed in (by id), the place tags a retag may
        take off, and every expense in the dates with the place it starts with."""
        if not (0 <= before <= MAX_EXTRA_DAYS and 0 <= after <= MAX_EXTRA_DAYS):
            raise ValueError(f"Extra days must be between 0 and {MAX_EXTRA_DAYS}")
        trip = await self._trip_repo.get_trip(trip_id)
        if trip is None:
            raise TravelNotFoundError(f"Trip {trip_id} not found")
        own = parse_default_tag_names(trip.default_tag_names)
        first, last = trip.start_date - timedelta(days=before), trip.end_date + timedelta(days=after)
        transactions = await self._link_repo.get_expenses_between(
            datetime.combine(first, time.min), datetime.combine(last + timedelta(days=1), time.min),
        )
        windows = await self.windows_for(first, last)
        trip_stays = await self._stay_windows(await self._stay_repo.get_stays(trip_id))
        linked = await self._linked_city_tags([t.id for t in transactions])
        cities = {str(w.city.city_id): w.city for w in trip_stays}
        for found in linked.values():
            cities.update({str(c.city_id): c for c in found if c})
        vocabulary = windows.place_vocabulary(list(cities.values()))
        rows = []
        for txn in transactions:
            rows.append(_Row(txn, self._start_place(txn, windows, linked.get(txn.id), cities)))
        return own, first, last, cities, vocabulary, rows

    @staticmethod
    def _start_place(
        txn: Transaction, windows: TripTagWindows, linked: list[CityTags | None] | None, cities: dict[str, CityTags],
    ) -> str:
        """Where a row starts: the place it already carries (a city of the list, or `trip-review`), else what it is
        linked to, else the only stay city of its day; `review` when not certain, `none` when there is no place."""
        current = _current(txn)
        if TRIP_REVIEW_TAG in current or _OLD_PENDING_TAG in current:
            return PLACE_REVIEW
        carried = [cid for cid, c in cities.items() if c.names[0] in current]
        if len(carried) == 1:
            return carried[0]
        names = windows.where(txn.date.date(), linked)
        if names == [TRIP_REVIEW_TAG] or len(carried) > 1:
            return PLACE_REVIEW
        chosen = [cid for cid, c in cities.items() if names and c.names[0] == names[0]]
        return chosen[0] if chosen else PLACE_NONE

    async def preview(self, trip_id: int, before: int = 0, after: int = 0) -> TripTagPreview:
        """Every expense in the trip's dates (plus `before` / `after` days), all marked, each with the place it
        starts with, for the user to mark, unmark and place."""
        own, first, last, cities, _, rows = await self._trip_rows(trip_id, before, after)
        return TripTagPreview(
            trip_id=trip_id, tags=own, first=first, last=last,
            cities=[TripTagCity(id=int(cid), name=c.names[0], tags=c.all_names) for cid, c in cities.items()],
            candidates=[
                TripTagCandidate(
                    transaction_id=r.txn.id, date=r.txn.date, amount=r.txn.amount, currency=r.txn.currency,
                    text=charge_text(r.txn), category_name=r.txn.category.name if r.txn.category else None,
                    tags=sorted(t.name for t in r.txn.tags), place=r.place,
                )
                for r in rows
            ],
        )

    @staticmethod
    def _place_names(place: str, cities: dict[str, CityTags]) -> list[str]:
        if place == PLACE_NONE:
            return []
        if place == PLACE_REVIEW:
            return [TRIP_REVIEW_TAG]
        if place not in cities:
            raise ValueError(f"City {place} is not one of the trip's")
        return cities[place].all_names

    async def apply(
        self, trip_id: int, items: list[ApplyTripTagsItem], before: int = 0, after: int = 0,
    ) -> ApplyTripTagsResult:
        """Give each marked expense the trip's tags and its chosen place (taking off the other place tags); an
        unmarked one that carries all the trip's tags loses them and its place tags. Other tags are left alone, and
        an unmarked charge that is not in the trip is not touched (it may belong to another trip on the same day)."""
        own, _, _, cities, vocabulary, rows = await self._trip_rows(trip_id, before, after)
        by_id = {r.txn.id: r for r in rows}
        unknown = [i.transaction_id for i in items if i.transaction_id not in by_id]
        if unknown:
            raise ValueError(f"Not an expense in the listed dates: {', '.join(str(i) for i in unknown)}")
        wanted = {
            i.transaction_id: _dedupe(own + self._place_names(i.place or by_id[i.transaction_id].place, cities))
            for i in items if i.marked
        }
        resolved = {t.name.lower(): t for t in await self._tag_repo.resolve_tags(_dedupe([n for w in wanted.values() for n in w]))}
        await self._session.flush()
        added = removed = tagged = untagged = 0
        for item in items:
            txn = by_id[item.transaction_id].txn
            current = _current(txn)
            if item.marked:
                names = wanted[txn.id]
                drop = (vocabulary - {n.lower() for n in names}) & current
                missing = [resolved[n.lower()] for n in names if n.lower() not in current]
                txn.tags = [t for t in txn.tags if t.name.lower() not in drop] + missing
                added, removed, tagged = added + len(missing), removed + len(drop), tagged + 1
            elif own and all(n in current for n in own):
                drop = (set(own) | vocabulary) & current
                txn.tags = [t for t in txn.tags if t.name.lower() not in drop]
                removed, untagged = removed + len(drop), untagged + 1
        await self._session.commit()
        logger.info(
            "Trip tags applied: trip_id=%d tagged=%d untagged=%d added=%d removed=%d",
            trip_id, tagged, untagged, added, removed,
        )
        return ApplyTripTagsResult(tags=own, added=added, removed=removed, tagged=tagged, untagged=untagged)

    async def retag_transaction(self, transaction_id: int) -> None:
        """After a link: the expense gets the tags of the trips it is linked to and its link's city (`trip-review`
        when its links name two cities), taking off the other place tags. Unlinking changes nothing."""
        txn = await self._link_repo.get_expense(transaction_id)
        if txn is None:
            return
        own: list[str] = []
        for trip_id in sorted(await self._link_repo.get_linked_trip_ids(transaction_id)):
            trip = await self._trip_repo.get_trip(trip_id)
            own += parse_default_tag_names(trip.default_tag_names) if trip else []
        if not own:
            return
        linked = (await self._linked_city_tags([txn.id])).get(txn.id, [])
        day = txn.date.date()
        windows = await self.windows_for(day, day)
        names = _dedupe(own + windows.where(day, linked))
        vocabulary = windows.place_vocabulary(linked)
        current = _current(txn)
        drop = (vocabulary - {n.lower() for n in names}) & current
        missing = [n for n in names if n.lower() not in current]
        if not (missing or drop):
            return
        resolved = {t.name.lower(): t for t in await self._tag_repo.resolve_tags(missing)}
        txn.tags = [t for t in txn.tags if t.name.lower() not in drop] + [resolved[n.lower()] for n in missing]
        await self._session.commit()
        logger.info("Link trip tags applied: transaction_id=%d added=%d removed=%d", txn.id, len(missing), len(drop))
