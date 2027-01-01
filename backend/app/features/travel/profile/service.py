import logging
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.budgets.repository import BudgetTargetRepository
from app.features.finance.tags.repository import TagRepository
from app.features.finance.transactions.repository import TransactionRepository
from app.features.finance.upcoming.service import UpcomingService
from app.features.organizer.calendar_events.schemas import EventFilters
from app.features.organizer.calendar_events.service import CalendarEventService
from app.features.organizer.time_off.rules import PTO_TAG, SCHOOL_TAG, is_pto_tag
from app.features.travel.ideas.repository import IdeaRepository
from app.features.travel.insights.service import TravelInsightsService
from app.features.travel.profile import free_time
from app.features.travel.profile.schemas import (
    FreeEvent,
    FreeWindowRead,
    ProfilePerson,
    PtoNeed,
    TravelBudgetFacts,
    TravelProfileRead,
    YearTrips,
)
from app.features.travel.settings_service import TravelSettingsService
from app.features.travel.trips.repository import TripRepository
from app.shared.protocols.holiday import HolidayProvider
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

TRAVEL_TAG = "travel"
HORIZON_DAYS = 365
_CENT = Decimal("0.01")
_SEASON_YEARS = 3


def parse_people(text: str, today: date) -> list[ProfilePerson]:
    """One person per line: a relation and a birth year ("child 2019"). Lines that don't fit are skipped."""
    people = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[-1].isdigit() or not 1900 <= int(parts[-1]) <= 2100:
            continue
        year = int(parts[-1])
        people.append(ProfilePerson(relation=" ".join(parts[:-1]), birth_year=year, age=max(today.year - year, 0)))
    return people


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


class TravelProfileService:
    """The travel profile (settings) plus the facts derived from it for trip planning: ages, the year's travel money,
    trips per year, the season split, and the free windows from school breaks, days off and public holidays."""

    def __init__(self, session: AsyncSession, holidays: HolidayProvider | None) -> None:
        self._settings = TravelSettingsService(session)
        self._tags = TagRepository(session)
        self._budgets = BudgetTargetRepository(session)
        self._transactions = TransactionRepository(session)
        self._upcoming = UpcomingService(session)
        self._trips = TripRepository(session)
        self._insights = TravelInsightsService(session)
        self._ideas = IdeaRepository(session)
        self._events = CalendarEventService(provider=None, session=session)
        self._holidays = holidays

    async def get(self) -> TravelProfileRead:
        today = local_today()
        settings = await self._settings.get()
        notes: list[str] = []
        school = await self._events_with_tags([SCHOOL_TAG], today)
        days_off = await self._days_off(today)
        holidays, holidays_ok = await self._public_holidays(today)
        if not holidays_ok:
            notes.append("Public holidays are not available (no holiday calendar): free windows come from events only.")
        if not school:
            notes.append("No school breaks are entered for the next 12 months (events tagged 'school holidays').")
        if not days_off:
            notes.append("No days off are entered (events tagged 'pto'): every adult workday of a trip counts as leave.")
        windows = self._windows(school, days_off, holidays, today, pto_days=self._pto_days(days_off))
        budget = await self._budget(today)
        notes.extend(budget.notes)
        return TravelProfileRead(
            as_of=today,
            people=parse_people(settings.profile_people, today),
            airports=[a.strip().upper() for a in settings.profile_airports.split(",") if a.strip()],
            max_flight_hours_kids=settings.profile_max_flight_hours_kids or None,
            max_flight_hours_adults=settings.profile_max_flight_hours_adults or None,
            direct_only=settings.profile_direct_only,
            likes=_lines(settings.profile_likes), dislikes=_lines(settings.profile_dislikes), notes=settings.profile_notes,
            budget=budget,
            trips_per_year=await self._trips_per_year(),
            season_split=await self._season_split(today),
            school_breaks=school, days_off=days_off, free_windows=windows,
            public_holidays_available=holidays_ok, notes_for_skill=notes,
        )

    async def get_budget(self) -> TravelBudgetFacts:
        """The year's travel money on its own (the profile computes much more)."""
        return await self._budget(local_today())

    async def pto_needed(self, start: date, end: date) -> PtoNeed:
        """The days off a trip from `start` to `end` takes: its workdays minus public holidays and planned days off."""
        today = local_today()
        holidays, holidays_ok = await self._public_holidays(today, start, end)
        pto = self._pto_days(await self._days_off(today, start, end))
        needed = free_time.pto_days_needed(start, end, holidays, pto)
        days = free_time.days_between(start, end)
        return PtoNeed(
            start=start, end=end, workdays=sum(1 for d in days if d.weekday() < 5),
            public_holidays=sorted(d for d in days if d in holidays),
            already_off=sorted(d for d in days if d.weekday() < 5 and d in pto),
            pto_days_needed=len(needed), days=needed, public_holidays_available=holidays_ok,
        )

    # ---- free time ----------------------------------------------------------------

    async def _days_off(self, today: date, start: date | None = None, end: date | None = None) -> list[FreeEvent]:
        """Everyone's days off: events tagged `pto` or `pto <name>`."""
        tags = [t for t in await self._events.get_distinct_tags() if is_pto_tag(t)]
        return await self._events_with_tags(tags, today, start, end) if tags else []

    async def _events_with_tags(
        self, tags: list[str], today: date, start: date | None = None, end: date | None = None
    ) -> list[FreeEvent]:
        first = start or today
        last = end or today + timedelta(days=HORIZON_DAYS)
        events = await self._events.get_events(EventFilters(
            limit=500, start_from=datetime.combine(first, time.min), start_to=datetime.combine(last, time.max),
            tags=tags, q=None, place_id=None,
        ))
        spans = []
        for event in events:
            first_day, last_day = free_time.event_span(event.start_datetime.date(), event.end_datetime.date())
            spans.append(FreeEvent(title=event.title, start=first_day, end=last_day))
        return sorted(spans, key=lambda e: (e.start, e.end))

    @staticmethod
    def _pto_days(days_off: list[FreeEvent]) -> set[date]:
        return {d for e in days_off for d in free_time.days_between(e.start, e.end)}

    async def _public_holidays(self, today: date, start: date | None = None, end: date | None = None) -> tuple[set[date], bool]:
        if self._holidays is None:
            return set(), False
        first = start or today
        last = min(end or today + timedelta(days=HORIZON_DAYS), first + timedelta(days=365))
        items = await self._holidays.get_holidays(first, last)
        # The null provider returns nothing for any range, as does a real calendar for a short stretch with no holiday:
        # an empty answer is reported as "not available" only so the skill says so instead of assuming none exist.
        return {item.date for item in items}, bool(items)

    @staticmethod
    def _windows(
        school: list[FreeEvent], days_off: list[FreeEvent], holidays: set[date], today: date, pto_days: set[date]
    ) -> list[FreeWindowRead]:
        ranges = [(e.start, e.end, "school holidays") for e in school] + [(e.start, e.end, "pto") for e in days_off]
        ranges += [(s, e, kind) for s, e, kind in free_time.long_weekends(holidays) if e >= today]
        windows = []
        for window in free_time.merge_windows(ranges):
            needed = free_time.pto_days_needed(window.start, window.end, holidays, pto_days)
            windows.append(FreeWindowRead(
                start=window.start, end=window.end, days=(window.end - window.start).days + 1,
                kinds=window.kinds, pto_days_needed=len(needed),
            ))
        return windows

    # ---- numbers --------------------------------------------------------------------

    async def _budget(self, today: date) -> TravelBudgetFacts:
        facts = TravelBudgetFacts(year=today.year, budget_set=False)
        tag = await self._tags.get_tag_by_name(TRAVEL_TAG)
        target = await self._budgets.get_open_tag(tag.id) if tag is not None else None
        if tag is None or target is None:
            facts.notes.append("No budget is set on the 'travel' finance tag: ask the user for this trip's budget.")
            return facts
        spent, _ = await self._transactions.get_tag_budget_spending(date(today.year, 1, 1), date(today.year, 12, 31), tag.id, [])
        upcoming = await self._upcoming.upcoming(months=12)
        committed = sum(
            (i.amount for i in upcoming.items if i.kind == "trip" and i.amount is not None and i.date.year == today.year),
            Decimal(0),
        )
        # Ideas booked but not yet a trip hold their confirmed budget (an idea that became a trip is already priced above).
        booked = sum(
            (i.budget_eur for i in await self._ideas.get_booked_without_trip() if i.budget_eur is not None), Decimal(0)
        )
        facts.committed_booked_ideas_eur = booked.quantize(_CENT)
        facts.budget_set = True
        facts.monthly_budget_eur = target.amount.quantize(_CENT)
        facts.year_budget_eur = (target.amount * 12).quantize(_CENT)
        facts.spent_this_year_eur = spent.quantize(_CENT)
        facts.committed_upcoming_eur = committed.quantize(_CENT)
        facts.left_eur = (
            facts.year_budget_eur - facts.spent_this_year_eur - facts.committed_upcoming_eur - facts.committed_booked_ideas_eur
        ).quantize(_CENT)
        return facts

    async def _trips_per_year(self) -> list[YearTrips]:
        insights = await self._insights.get_insights(include_upcoming=True)
        return [YearTrips(year=y.year, trips=y.trips, nights=y.nights) for y in insights.years]

    async def _season_split(self, today: date) -> dict[str, int]:
        trips = await self._trips.get_trips_in_window(date(today.year - _SEASON_YEARS, 1, 1), today)
        return dict(Counter(free_time.season_of(t.start_date) for t in trips))
