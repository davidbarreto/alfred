from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class ProfilePerson(BaseModel):
    relation: str
    birth_year: int
    # On `as_of` (the year difference: a birthday later in the year is not known).
    age: int


class TravelBudgetFacts(BaseModel):
    """The year's travel money, from the finance budget on the `travel` tag (monthly) times 12."""

    year: int
    budget_set: bool
    monthly_budget_eur: Decimal | None = None
    year_budget_eur: Decimal | None = None
    spent_this_year_eur: Decimal = Decimal("0.00")
    # Upcoming trips priced from what past trips cost per day, minus what is already charged.
    committed_upcoming_eur: Decimal = Decimal("0.00")
    # Money set aside for ideas the user booked that are not yet a trip.
    committed_booked_ideas_eur: Decimal = Decimal("0.00")
    left_eur: Decimal | None = None
    notes: list[str] = []


class YearTrips(BaseModel):
    year: int
    trips: int
    nights: int


class FreeEvent(BaseModel):
    title: str
    start: date
    end: date


class FreeWindowRead(BaseModel):
    start: date
    end: date
    days: int
    # What the window is made of: school holidays, pto, long weekend, bridge.
    kinds: list[str]
    # Workdays in it with no public holiday and no planned day off: what a trip filling the window costs in leave.
    pto_days_needed: int


class TravelProfileRead(BaseModel):
    as_of: date
    people: list[ProfilePerson]
    airports: list[str]
    max_flight_hours_kids: int | None
    max_flight_hours_adults: int | None
    direct_only: bool
    likes: list[str]
    dislikes: list[str]
    notes: str
    budget: TravelBudgetFacts
    trips_per_year: list[YearTrips]
    # Trips of the last three years by the season they started in.
    season_split: dict[str, int]
    school_breaks: list[FreeEvent]
    days_off: list[FreeEvent]
    free_windows: list[FreeWindowRead]
    # False without a holiday calendar: the free windows then come from events only.
    public_holidays_available: bool
    notes_for_skill: list[str] = []


class PtoNeed(BaseModel):
    start: date
    end: date
    workdays: int
    public_holidays: list[date]
    already_off: list[date]
    pto_days_needed: int
    days: list[date]
    public_holidays_available: bool
