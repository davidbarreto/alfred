from decimal import Decimal

from pydantic import BaseModel

from app.features.travel.constants import LEG_MODES


def _no_legs() -> dict[str, int]:
    return {mode: 0 for mode in LEG_MODES}


class InsightsSpend(BaseModel):
    """What the trips cost, by the trip Cost card's rule (EUR): `total_eur` = linked (each charge once per trip) +
    tagged (tagged, not linked). `by_kind` splits the linked part (a charge linked under two kinds is under both);
    charges with no EUR amount are counted in `unconverted_count`, never as zero."""

    total_eur: Decimal = Decimal("0.00")
    linked_eur: Decimal = Decimal("0.00")
    tagged_eur: Decimal = Decimal("0.00")
    by_kind: dict[str, Decimal] = {}
    unconverted_count: int = 0


class InsightsFigures(BaseModel):
    trips: int = 0
    # Trip days, start to end inclusive (a day two trips share counts once).
    days: int = 0
    # Stay nights so far, by the city pages' rule (local dates from check-in up to check-out, none after today).
    nights: int = 0
    # Distinct cities and countries with a stay or a visited visit; `new_*` were never in an earlier trip.
    cities: int = 0
    countries: int = 0
    new_cities: int = 0
    new_countries: int = 0
    # Distinct places with a visited visit or a stay that has begun.
    places_visited: int = 0
    legs: int = 0
    legs_by_mode: dict[str, int] = {}
    spend: InsightsSpend = InsightsSpend()


class YearInsights(InsightsFigures):
    """The trips that start in `year` (a trip over New Year counts once, in its start year)."""

    year: int


class TravelInsights(BaseModel):
    include_upcoming: bool
    tags: list[str]
    # Only years with a trip, oldest first.
    years: list[YearInsights]
    # All years together: cities, countries and places are distinct over everything, not a sum of the years.
    totals: InsightsFigures
