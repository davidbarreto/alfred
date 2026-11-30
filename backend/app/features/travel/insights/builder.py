"""Pure: per-year travel figures from the trips' stays, visited visits, legs and spend. No DB or IO.

Rows are anything with the named attributes (SQLAlchemy rows from `TravelInsightsRepository`):
trips `id, start_date, end_date`; stays `trip_id, place_id, city_id, country_id, check_in_at, check_out_at, timezone`;
visits `trip_id, place_id, city_id, country_id`; legs `trip_id, mode`.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.features.travel.cities.service import stay_nights
from app.features.travel.constants import LEG_MODES
from app.features.travel.insights.schemas import InsightsFigures, InsightsSpend, TravelInsights, YearInsights
from app.features.travel.transaction_links.schemas import TripSpend


@dataclass
class _Bucket:
    trips: int = 0
    days: set[date] = field(default_factory=set)
    nights: set[date] = field(default_factory=set)
    cities: set[int] = field(default_factory=set)
    countries: set[int] = field(default_factory=set)
    places: set[int] = field(default_factory=set)
    legs: dict[str, int] = field(default_factory=lambda: {mode: 0 for mode in LEG_MODES})
    total: Decimal = Decimal("0.00")
    linked: Decimal = Decimal("0.00")
    tagged: Decimal = Decimal("0.00")
    by_kind: dict[str, Decimal] = field(default_factory=dict)
    unconverted: int = 0


def _first_years(trips: list, stays: list, visits: list) -> tuple[dict[int, int], dict[int, int]]:
    """City id and country id -> the start year of the first trip that went there (a stay or a visited visit)."""
    year_of = {t.id: t.start_date.year for t in trips}
    cities: dict[int, int] = {}
    countries: dict[int, int] = {}
    for row in [*stays, *visits]:
        year = year_of.get(row.trip_id)
        if year is None:
            continue
        cities[row.city_id] = min(year, cities.get(row.city_id, year))
        countries[row.country_id] = min(year, countries.get(row.country_id, year))
    return cities, countries


def _add_spend(bucket: _Bucket, spend: TripSpend | None) -> None:
    if spend is None:
        return
    bucket.total += spend.overall.total_eur
    bucket.linked += spend.linked.total_eur
    bucket.tagged += spend.tagged.total_eur
    bucket.unconverted += spend.overall.unconverted_count
    for kind in spend.by_kind:
        bucket.by_kind[kind.kind] = bucket.by_kind.get(kind.kind, Decimal("0.00")) + kind.total_eur


def _fill(bucket: _Bucket, trip, stays: list, visits: list, legs: list, spend: TripSpend | None, today: date,
          now: datetime) -> None:
    bucket.trips += 1
    bucket.days.update(trip.start_date + timedelta(days=i) for i in range((trip.end_date - trip.start_date).days + 1))
    for stay in stays:
        bucket.nights.update(stay_nights(stay.check_in_at, stay.check_out_at, stay.timezone, today))
        bucket.cities.add(stay.city_id)
        bucket.countries.add(stay.country_id)
        if stay.check_in_at <= now:
            bucket.places.add(stay.place_id)
    for visit in visits:
        bucket.cities.add(visit.city_id)
        bucket.countries.add(visit.country_id)
        bucket.places.add(visit.place_id)
    for leg in legs:
        mode = leg.mode if leg.mode in bucket.legs else "other"
        bucket.legs[mode] += 1
    _add_spend(bucket, spend)


def _figures(bucket: _Bucket, new_cities: int, new_countries: int) -> dict:
    return dict(
        trips=bucket.trips,
        days=len(bucket.days),
        nights=len(bucket.nights),
        cities=len(bucket.cities),
        countries=len(bucket.countries),
        new_cities=new_cities,
        new_countries=new_countries,
        places_visited=len(bucket.places),
        legs=sum(bucket.legs.values()),
        legs_by_mode=bucket.legs,
        spend=InsightsSpend(
            total_eur=bucket.total,
            linked_eur=bucket.linked,
            tagged_eur=bucket.tagged,
            by_kind=dict(sorted(bucket.by_kind.items())),
            unconverted_count=bucket.unconverted,
        ),
    )


def _by_trip(rows: list) -> dict[int, list]:
    found: dict[int, list] = {}
    for row in rows:
        found.setdefault(row.trip_id, []).append(row)
    return found


def build_insights(
    trips: list,
    shown_ids: set[int],
    stays: list,
    visits: list,
    legs: list,
    spends: dict[int, TripSpend],
    today: date,
    now: datetime,
    include_upcoming: bool = False,
    tags: list[str] | None = None,
) -> TravelInsights:
    """`trips` are all the trips in scope (used to tell when a city or country was first visited); only those in
    `shown_ids` (the tag filter) are counted. Each trip goes to the year it starts in."""
    first_city, first_country = _first_years(trips, stays, visits)
    stays_of, visits_of, legs_of = _by_trip(stays), _by_trip(visits), _by_trip(legs)
    years: dict[int, _Bucket] = {}
    totals = _Bucket()
    for trip in trips:
        if trip.id not in shown_ids:
            continue
        args = (trip, stays_of.get(trip.id, []), visits_of.get(trip.id, []), legs_of.get(trip.id, []),
                spends.get(trip.id), today, now)
        _fill(years.setdefault(trip.start_date.year, _Bucket()), *args)
        _fill(totals, *args)
    rows = [
        YearInsights(
            year=year,
            **_figures(
                bucket,
                new_cities=sum(1 for c in bucket.cities if first_city.get(c) == year),
                new_countries=sum(1 for c in bucket.countries if first_country.get(c) == year),
            ),
        )
        for year, bucket in sorted(years.items())
    ]
    return TravelInsights(
        include_upcoming=include_upcoming,
        tags=tags or [],
        years=rows,
        totals=InsightsFigures(**_figures(totals, new_cities=len(totals.cities), new_countries=len(totals.countries))),
    )
