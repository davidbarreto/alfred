import logging
import statistics
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.loans.amortization import add_months
from app.features.finance.upcoming.schemas import KnownExpense, UpcomingMonthTotal, UpcomingResponse
from app.features.organizer.contacts.repository import ContactRepository
from app.features.travel.transaction_links.service import TransactionLinkService
from app.features.travel.trips.repository import TripRepository
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

D = Decimal
_CENT = D("0.01")
_PAST_START = date(2000, 1, 1)


def _next_birthday(birthday: date, today: date) -> date:
    for year in (today.year, today.year + 1):
        try:
            candidate = birthday.replace(year=year)
        except ValueError:  # 29 February in a non-leap year
            candidate = date(year, 3, 1)
        if candidate >= today:
            return candidate
    raise AssertionError("unreachable")


class UpcomingService:
    """The known spending ahead: planned trips (priced from what past trips cost per day, minus what is already
    charged) and birthdays (listed, never priced: Alfred holds no gift budget). Feeds the advisor's forecast."""

    def __init__(self, session: AsyncSession) -> None:
        self._trips = TripRepository(session)
        self._spends = TransactionLinkService(session)
        self._contacts = ContactRepository(session)

    async def upcoming(self, months: int = 6) -> UpcomingResponse:
        today = local_today()
        last_day = add_months(today.replace(day=1), months) - timedelta(days=1)
        notes: list[str] = []
        items = await self._trip_items(today, last_day, notes)
        items += await self._birthday_items(today, last_day)
        items.sort(key=lambda i: (i.date, i.label))

        totals: dict[str, Decimal] = {}
        for item in items:
            if item.amount is not None:
                totals[item.date.strftime("%Y-%m")] = totals.get(item.date.strftime("%Y-%m"), D(0)) + item.amount
        unpriced = sum(1 for i in items if i.amount is None)
        if any(i.kind == "birthday" for i in items):
            notes.append("Birthdays are listed without an amount: Alfred stores no gift budget.")
        logger.debug("Upcoming expenses: months=%d items=%d unpriced=%d", months, len(items), unpriced)
        return UpcomingResponse(
            as_of=today, months=months, items=items,
            monthly_totals=[UpcomingMonthTotal(period=p, total=t.quantize(_CENT)) for p, t in sorted(totals.items())],
            priced_total=sum(totals.values(), D(0)).quantize(_CENT), unpriced_count=unpriced, notes=notes,
        )

    async def _trip_items(self, today: date, last_day: date, notes: list[str]) -> list[KnownExpense]:
        upcoming = [t for t in await self._trips.get_trips_in_window(today, last_day) if t.start_date >= today]
        if not upcoming:
            return []
        past = await self._trips.get_trips_in_window(_PAST_START, today - timedelta(days=1))
        past = [t for t in past if t.end_date < today]
        spends = await self._spends.get_trip_spends([*past, *upcoming])
        daily = [
            spends[t.id].overall.total_eur / ((t.end_date - t.start_date).days + 1)
            for t in past if spends[t.id].overall.total_eur > 0
        ]
        typical_daily = D(str(statistics.median(daily))) if daily else None
        if typical_daily is None:
            notes.append("No past trip has recorded spend, so planned trips are not priced.")
        elif len(daily) < 3:
            notes.append(f"Trip estimates rest on {len(daily)} past trip(s): treat them as rough.")

        items = []
        for trip in upcoming:
            days = (trip.end_date - trip.start_date).days + 1
            charged = spends[trip.id].overall.total_eur
            if typical_daily is None:
                amount, basis = None, "no past trip spend to price it from"
            else:
                amount = max(typical_daily * days - charged, D(0)).quantize(_CENT)
                basis = f"typical daily cost of {len(daily)} past trip(s) x {days} days, minus what is already charged"
            items.append(KnownExpense(
                kind="trip", label=trip.name, date=trip.start_date, amount=amount,
                already_charged=charged.quantize(_CENT), basis=basis,
            ))
        return items

    async def _birthday_items(self, today: date, last_day: date) -> list[KnownExpense]:
        items = []
        for contact in await self._contacts.get_all_with_birthday():
            if contact.is_self or contact.birthday is None:
                continue
            day = _next_birthday(contact.birthday, today)
            if day <= last_day:
                items.append(KnownExpense(kind="birthday", label=contact.name, date=day, basis="no gift budget stored"))
        return items
