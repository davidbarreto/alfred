"""Finance tags for trip expenses: a trip's (`trips.default_tag_names`) and one place, a city (its name, lowercase,
plus its `default_tag_names`) and its country.

Trip tags are suggested, not forced: an import offers them per row, the trip's *Apply default tags* lists the charges to
mark or unmark, and only a link puts them on by itself. A charge that looks like home life (its merchant text and
currency show up often away from any trip) is offered unmarked, and the town its text names is not taken as where it
was spent: a merchant's text often names its head office (an airline or a ride app "Dublin" charged at home).

A city is never stamped on a day the user lived there (`location.residences`), nor when it is the Home place's city.
"""
import logging
import re
from collections.abc import Callable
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
from app.features.travel.transaction_links.schemas import ApplyDefaultTagsResult, TripTagCandidate, TripTagPreview
from app.features.travel.trips.repository import TripRepository
from app.features.travel.zones import to_local
from app.shared.utils.tags import normalize_tag_name, plain_tag_name

logger = logging.getLogger(__name__)

# Only spending is stamped: a refund or a transfer inside a trip is not a trip expense by itself.
TAGGED_TYPE = "expense"
# A charge on a day shared by two stay cities, when nothing says which: for the user to settle by hand.
PENDING_CITY_TAG = "pending-city"
# A charge whose merchant text and currency show up this often away from every trip looks like home life (a gym direct
# debit, the corner supermarket): its trip tags are offered unmarked.
HOME_REPEATS = 3
# Days around a trip that do not count as "away from it": card charges post a day or two late.
TRIP_MARGIN_DAYS = 3
# How much of the cleaned text identifies a merchant.
CHARGE_KEY_LENGTH = 30


def charge_text(bank_description: str | None, merchant: str | None, description: str | None) -> str:
    """The text that names a charge's merchant: the bank's, else the merchant, else the description."""
    return bank_description or merchant or description or ""


def charge_key(text: str | None) -> str:
    """The text a charge repeats every time at the same merchant: lowercase, without digits and `*` (card numbers,
    references), spaces collapsed, first `CHARGE_KEY_LENGTH` characters. Mirrors `charge_key_sql`."""
    cleaned = re.sub(r"\s+", " ", re.sub(r"[0-9*]+", "", (text or "").lower())).strip(" ")
    return cleaned[:CHARGE_KEY_LENGTH]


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


@dataclass(frozen=True)
class Charge:
    """What a not-yet-saved charge (an import row) says about itself."""
    day: date
    type: str
    currency: str
    bank_description: str | None = None
    merchant: str | None = None
    description: str | None = None

    @property
    def place_text(self) -> str:
        return " ".join(p for p in (self.bank_description, self.description, self.merchant) if p)

    @property
    def key(self) -> str:
        return charge_key(charge_text(self.bank_description, self.merchant, self.description))


@dataclass(frozen=True)
class TripTagSuggestion:
    """The trip tags a charge would carry (its day's trip tags and its place) and whether to apply them by default."""
    names: list[str]
    on: bool


@dataclass
class _Plan:
    txn: Transaction
    wanted: list[str]
    drop: set[str]
    vocabulary: set[str]


def _place_text(txn: Transaction) -> str:
    return " ".join(p for p in (txn.bank_description, txn.description, txn.merchant) if p)


def _key(txn: Transaction) -> str:
    return charge_key(charge_text(txn.bank_description, txn.merchant, txn.description))


def _current(txn: Transaction) -> set[str]:
    return {t.name.lower() for t in txn.tags}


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

    async def _home_repeats(self, keys: list[tuple[str, str]]) -> dict[tuple[str, str], int]:
        wanted = sorted({(k, c) for k, c in keys if k})
        return await self._link_repo.count_home_repeats(wanted, CHARGE_KEY_LENGTH, TRIP_MARGIN_DAYS) if wanted else {}

    @staticmethod
    def _looks_like_home(repeats: dict[tuple[str, str], int], key: str, currency: str) -> bool:
        """Whether a charge's merchant text and currency show up often away from every trip. A town the text names
        does not change that: it is often the merchant's head office."""
        return repeats.get((key, currency), 0) >= HOME_REPEATS

    async def _home_ids(self, transactions: list[Transaction]) -> set[int]:
        repeats = await self._home_repeats([(_key(t), t.currency) for t in transactions])
        return {t.id for t in transactions if self._looks_like_home(repeats, _key(t), t.currency)}

    async def suggest(self, charges: list[Charge]) -> list[TripTagSuggestion | None]:
        """For each charge, the trip tags it would carry and whether to apply them by default (not when it looks
        like home life); None when no trip or stay covers it."""
        expenses = [c for c in charges if c.type == TAGGED_TYPE]
        if not expenses:
            return [None] * len(charges)
        days = [c.day for c in expenses]
        windows = await self.windows_for(min(days), max(days))
        repeats = await self._home_repeats([(c.key, c.currency) for c in expenses])
        found: list[TripTagSuggestion | None] = []
        for c in charges:
            home = self._looks_like_home(repeats, c.key, c.currency)
            names = windows.names_for(c.day, c.type, None if home else c.place_text)
            found.append(TripTagSuggestion(names, not home) if names else None)
        return found

    async def _plans(
        self, transactions: list[Transaction], windows: TripTagWindows, keep_choice: bool,
        trip_names: Callable[[Transaction], list[str]], home_ids: set[int] = frozenset(),
    ) -> list[_Plan]:
        """What each expense should carry: `trip_names` plus exactly one place (see `TripTagWindows.where`; the bank
        text of a charge in `home_ids` names no town), and the place tags to take off because they no longer apply."""
        home_city_id = await self._home_city_id()
        linked = await self._link_repo.get_linked_cities([t.id for t in transactions])
        plans: list[_Plan] = []
        for txn in transactions:
            cities = [None if c is None or c.id == home_city_id else city_tags(c) for c in linked.get(txn.id, [])]
            current = _current(txn)
            day = txn.date.date()
            text = None if txn.id in home_ids else _place_text(txn)
            wanted = _dedupe(trip_names(txn) + windows.where(day, text, cities, current if keep_choice else None))
            vocabulary = windows.place_vocabulary(cities)
            plans.append(_Plan(txn, wanted, (vocabulary - {n.lower() for n in wanted}) & current, vocabulary))
        return plans

    async def _write(self, marked: list[_Plan], unmarked: list[tuple[Transaction, set[str]]] = ()) -> tuple[list[str], int, int]:
        """Give each marked expense its wanted tags (taking off its stale place tags) and take `names` off each
        unmarked one. Other tags are left alone. Returns every name the marked expenses carry, rows added and
        rows removed."""
        tags = {t.name.lower(): t for t in await self._tag_repo.resolve_tags(_dedupe([n for p in marked for n in p.wanted]))}
        await self._session.flush()
        added = removed = 0
        for plan in marked:
            have = _current(plan.txn)
            missing = [tags[n.lower()] for n in plan.wanted if n.lower() not in have]
            if missing or plan.drop:
                plan.txn.tags = [t for t in plan.txn.tags if t.name.lower() not in plan.drop] + missing
                added += len(missing)
                removed += len(plan.drop)
        for txn, names in unmarked:
            kept = [t for t in txn.tags if t.name.lower() not in names]
            removed += len(txn.tags) - len(kept)
            txn.tags = kept
        await self._session.commit()
        if added or removed:
            logger.info("Trip tags retagged: transactions=%d added=%d removed=%d", len(marked) + len(unmarked), added, removed)
        return _dedupe([n for p in marked for n in p.wanted]), added, removed

    async def _trip_candidates(self, trip_id: int) -> tuple[list[str], list[tuple[_Plan, set[str], bool, str]]]:
        """The trip's tags and every expense *Apply default tags* lists: dated in the trip or its stays, or linked to
        it; each with its plan, what unmarking takes off, whether it starts marked and why."""
        trip = await self._trip_repo.get_trip(trip_id)
        if trip is None:
            raise TravelNotFoundError(f"Trip {trip_id} not found")
        own = parse_default_tag_names(trip.default_tag_names)
        days = [trip.start_date, trip.end_date] + [
            d for w in await self._stay_windows(await self._stay_repo.get_stays(trip_id)) for d in (w.start, w.end)
        ]
        first, last = min(days), max(days)
        dated = await self._link_repo.get_expenses_between(
            datetime.combine(first, time.min), datetime.combine(last + timedelta(days=1), time.min),
        )
        linked_ids = await self._link_repo.get_trip_linked_ids(trip_id)
        transactions = sorted(
            dated + await self._link_repo.get_expenses(linked_ids - {t.id for t in dated}), key=lambda t: (t.date, t.id),
        )
        all_days = [first, last] + [t.date.date() for t in transactions]
        windows = await self.windows_for(min(all_days), max(all_days))
        home_ids = await self._home_ids(transactions)
        plans = await self._plans(
            transactions, windows, True, lambda t: _dedupe(own + windows.trip_names(t.date.date())), home_ids,
        )
        found = []
        for plan in plans:
            txn, current = plan.txn, _current(plan.txn)
            if not plan.wanted:
                continue
            places = [n for n in plan.wanted if n.lower() in plan.vocabulary]
            in_trip = all(n in current for n in own) if own else any(n.lower() in current for n in places)
            unmark = ({n.lower() for n in plan.wanted} | plan.vocabulary) & current
            if txn.id in linked_ids:
                selected, reason = True, "linked"
            elif in_trip:
                selected, reason = True, "tagged"
            elif txn.id in home_ids:
                selected, reason = False, "home"
            else:
                selected, reason = True, "trip_day"
            found.append((plan, unmark, selected, reason))
        return own, found

    async def preview(self, trip_id: int) -> TripTagPreview:
        """The expenses *Apply default tags* would tag, each marked or not by default, for the user to choose."""
        own, found = await self._trip_candidates(trip_id)
        candidates = []
        for plan, unmark, selected, reason in found:
            txn, current = plan.txn, _current(plan.txn)
            candidates.append(TripTagCandidate(
                transaction_id=txn.id, date=txn.date, amount=txn.amount, currency=txn.currency,
                text=charge_text(txn.bank_description, txn.merchant, txn.description),
                category_name=txn.category.name if txn.category else None,
                tags=sorted(t.name for t in txn.tags),
                add=[n for n in plan.wanted if n.lower() not in current], remove=sorted(plan.drop),
                unmark_remove=sorted(unmark), selected=selected, reason=reason,
            ))
        return TripTagPreview(trip_id=trip_id, tags=own, candidates=candidates)

    async def apply(self, trip_id: int, transaction_ids: list[int] | None = None) -> ApplyDefaultTagsResult:
        """Tag the marked expenses of the trip (`transaction_ids`, else the default selection) with its tags and their
        place; the listed ones left unmarked lose the trip's and place tags they carry."""
        own, found = await self._trip_candidates(trip_id)
        chosen = {plan.txn.id for plan, _, selected, _ in found if selected} if transaction_ids is None else set(transaction_ids)
        marked = [plan for plan, _, _, _ in found if plan.txn.id in chosen]
        unmarked = [] if transaction_ids is None else [
            (plan.txn, unmark) for plan, unmark, _, _ in found if plan.txn.id not in chosen and unmark
        ]
        names, added, removed = await self._write(marked, unmarked)
        logger.info(
            "Trip default tags applied: trip_id=%d marked=%d unmarked=%d added=%d removed=%d",
            trip_id, len(marked), len(unmarked), added, removed,
        )
        return ApplyDefaultTagsResult(
            tags=names or own, added=added, removed=removed, tagged=len(marked), untagged=len(unmarked),
        )

    async def apply_to_stay(self, stay: Stay) -> int:
        """Place again the expenses on a new or changed stay's days that are already in a trip (they carry its tags)
        or linked; nothing is added to the others. A day it now shares with another city goes back to
        `pending-city` unless a link or the bank text (not a home-life merchant's) settles it."""
        start, end = to_local(stay.check_in_at, stay.timezone).date(), to_local(stay.check_out_at, stay.timezone).date()
        windows = await self.windows_for(start, end)
        transactions = await self._link_repo.get_expenses_between(
            datetime.combine(start, time.min), datetime.combine(end + timedelta(days=1), time.min),
        )
        plans = await self._plans(transactions, windows, False, lambda t: [], await self._home_ids(transactions))
        linked = await self._link_repo.get_linked_cities([t.id for t in transactions])
        kept = [p for p in plans if p.txn.id in linked or self._in_trip(p, windows)]
        names, added, _ = await self._write(kept)
        if names:
            logger.info("Stay city tags applied: stay_id=%d tags=%d added=%d", stay.id, len(names), added)
        return added

    @staticmethod
    def _in_trip(plan: _Plan, windows: TripTagWindows) -> bool:
        """Whether an expense already counts for its day's trip (it carries the trip tags), or, on a day no trip
        covers, for a place (it carries a place tag)."""
        current = _current(plan.txn)
        day_names = windows.trip_names(plan.txn.date.date())
        if day_names:
            return all(n.lower() in current for n in day_names)
        return bool(plan.vocabulary & current)

    async def retag_transaction(self, transaction_id: int) -> None:
        """After a link change: a linked expense gets the tags of the trips it is linked to and its link's place,
        whatever its date; one no longer linked is placed again only if it is still in a trip."""
        txn = await self._link_repo.get_expense(transaction_id)
        if txn is None:
            return
        day = txn.date.date()
        windows = await self.windows_for(day, day)
        own: list[str] = []
        for trip_id in sorted(await self._link_repo.get_linked_trip_ids(transaction_id)):
            trip = await self._trip_repo.get_trip(trip_id)
            own += parse_default_tag_names(trip.default_tag_names) if trip else []
        plans = await self._plans([txn], windows, True, lambda t: _dedupe(own), await self._home_ids([txn]))
        linked = await self._link_repo.get_linked_cities([txn.id])
        if own or txn.id in linked or self._in_trip(plans[0], windows):
            await self._write(plans)
