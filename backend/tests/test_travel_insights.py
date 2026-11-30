from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.features.travel.insights.builder import build_insights
from app.features.travel.insights.repository import TravelInsightsRepository
from app.features.travel.insights.schemas import TravelInsights
from app.features.travel.insights.service import TravelInsightsService
from app.features.travel.transaction_links.schemas import Cost, KindCost, TripSpend

AUTH = {"Authorization": "Bearer test-api-token"}
TODAY = date(2026, 11, 30)
NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


def _trip(id, start, end, tags=()):
    return SimpleNamespace(id=id, start_date=start, end_date=end, tags=[SimpleNamespace(name=t) for t in tags])


def _stay(trip_id, place_id, city_id, country_id, check_in, check_out, zone="UTC"):
    return SimpleNamespace(trip_id=trip_id, place_id=place_id, city_id=city_id, country_id=country_id,
                           check_in_at=check_in, check_out_at=check_out, timezone=zone)


def _visit(trip_id, place_id, city_id, country_id):
    return SimpleNamespace(trip_id=trip_id, place_id=place_id, city_id=city_id, country_id=country_id)


def _leg(trip_id, mode):
    return SimpleNamespace(trip_id=trip_id, mode=mode)


def _spend(linked="0.00", tagged="0.00", unconverted=0, kinds=None):
    linked_cost = Cost(total_eur=Decimal(linked), transaction_count=1)
    tagged_cost = Cost(total_eur=Decimal(tagged), transaction_count=1, unconverted_count=unconverted)
    return TripSpend(
        linked=linked_cost,
        tagged=tagged_cost,
        overall=Cost(total_eur=Decimal(linked) + Decimal(tagged), transaction_count=2, unconverted_count=unconverted),
        by_kind=[KindCost(kind=k, total_eur=Decimal(v), transaction_count=1) for k, v in (kinds or {}).items()],
    )


def _utc(y, m, d, h=12):
    return datetime(y, m, d, h, tzinfo=timezone.utc)


def _build(trips, stays=(), visits=(), legs=(), spends=None, shown=None):
    return build_insights(
        trips, shown if shown is not None else {t.id for t in trips}, list(stays), list(visits), list(legs),
        spends or {}, TODAY, NOW,
    )


class TestBuildInsights:
    def test_a_trip_goes_to_the_year_it_starts_in_even_over_new_year(self):
        result = _build([_trip(1, date(2024, 12, 28), date(2025, 1, 3)), _trip(2, date(2025, 6, 1), date(2025, 6, 2))])
        assert [(y.year, y.trips, y.days) for y in result.years] == [(2024, 1, 7), (2025, 1, 2)]
        assert (result.totals.trips, result.totals.days) == (2, 9)

    def test_years_without_trips_are_left_out(self):
        result = _build([_trip(1, date(2022, 5, 1), date(2022, 5, 1)), _trip(2, date(2025, 5, 1), date(2025, 5, 1))])
        assert [y.year for y in result.years] == [2022, 2025]

    def test_cities_and_countries_are_distinct_and_new_only_the_first_time(self):
        trips = [_trip(1, date(2024, 3, 1), date(2024, 3, 5)), _trip(2, date(2025, 3, 1), date(2025, 3, 5))]
        stays = [_stay(1, 10, 100, 1000, _utc(2024, 3, 1), _utc(2024, 3, 5)),
                 _stay(2, 11, 100, 1000, _utc(2025, 3, 1), _utc(2025, 3, 3))]
        visits = [_visit(1, 12, 100, 1000), _visit(2, 13, 101, 1001)]
        result = _build(trips, stays, visits)
        y2024, y2025 = result.years
        assert (y2024.cities, y2024.countries, y2024.new_cities, y2024.new_countries) == (1, 1, 1, 1)
        assert (y2025.cities, y2025.countries, y2025.new_cities, y2025.new_countries) == (2, 2, 1, 1)
        assert (result.totals.cities, result.totals.countries) == (2, 2)

    def test_new_is_judged_against_every_trip_even_those_the_tag_filter_hides(self):
        trips = [_trip(1, date(2023, 3, 1), date(2023, 3, 5)), _trip(2, date(2025, 3, 1), date(2025, 3, 5))]
        visits = [_visit(1, 12, 100, 1000), _visit(2, 13, 100, 1000)]
        result = _build(trips, visits=visits, shown={2})
        assert [(y.year, y.cities, y.new_cities) for y in result.years] == [(2025, 1, 0)]

    def test_places_visited_need_a_visited_visit_or_a_begun_stay(self):
        trips = [_trip(1, date(2026, 11, 25), date(2026, 12, 5))]
        stays = [_stay(1, 10, 100, 1000, _utc(2026, 11, 25), _utc(2026, 11, 29)),
                 _stay(1, 11, 101, 1000, _utc(2026, 12, 1), _utc(2026, 12, 5))]
        result = _build(trips, stays, [_visit(1, 12, 100, 1000)])
        year = result.years[0]
        assert year.places_visited == 2  # place 11's stay has not begun
        assert year.cities == 2  # a planned stay still names where the trip goes

    def test_nights_follow_the_city_rule_and_stop_today(self):
        trips = [_trip(1, date(2026, 11, 26), date(2026, 12, 3))]
        stays = [_stay(1, 10, 100, 1000, _utc(2026, 11, 26, 15), _utc(2026, 11, 28, 10)),
                 _stay(1, 11, 100, 1000, _utc(2026, 11, 27, 15), _utc(2026, 12, 3, 10))]
        # 26, 27 (shared), 28, 29, 30: none after today
        assert _build(trips, stays).years[0].nights == 5

    def test_legs_by_mode(self):
        trips = [_trip(1, date(2025, 3, 1), date(2025, 3, 5))]
        legs = [_leg(1, "flight"), _leg(1, "flight"), _leg(1, "train"), _leg(1, "car")]
        year = _build(trips, legs=legs).years[0]
        assert year.legs == 4
        assert year.legs_by_mode == {"flight": 2, "train": 1, "bus": 0, "ferry": 0, "car": 1, "other": 0}

    def test_spend_sums_overall_linked_by_kind_tagged_and_unconverted(self):
        trips = [_trip(1, date(2025, 3, 1), date(2025, 3, 5)), _trip(2, date(2025, 8, 1), date(2025, 8, 5))]
        spends = {
            1: _spend("300.00", "50.00", 1, {"flight": "200.00", "lodging": "100.00"}),
            2: _spend("100.00", "0.00", 0, {"lodging": "100.00"}),
        }
        spend = _build(trips, spends=spends).years[0].spend
        assert (spend.total_eur, spend.linked_eur, spend.tagged_eur) == (Decimal("450.00"), Decimal("400.00"), Decimal("50.00"))
        assert spend.by_kind == {"flight": Decimal("200.00"), "lodging": Decimal("200.00")}
        assert spend.unconverted_count == 1

    def test_a_trip_with_nothing_has_zero_figures(self):
        year = _build([_trip(1, date(2025, 3, 1), date(2025, 3, 1))]).years[0]
        assert (year.trips, year.days, year.nights, year.cities, year.legs, year.spend.total_eur) == (1, 1, 0, 0, 0, Decimal("0.00"))

    def test_no_trips(self):
        result = _build([])
        assert result.years == [] and result.totals.trips == 0


class TestInsightsService:
    @pytest.fixture
    def service(self):
        svc = TravelInsightsService(AsyncMock())
        svc._repo = AsyncMock()
        svc._costs = AsyncMock()
        svc._costs.get_trip_spends.return_value = {}
        for name in ("get_stays", "get_visited_visits", "get_leg_modes"):
            getattr(svc._repo, name).return_value = []
        return svc

    async def test_tag_filter_keeps_trips_carrying_every_tag_case_insensitively(self, service):
        service._repo.get_trips.return_value = [
            _trip(1, date(2025, 1, 1), date(2025, 1, 2), ["family", "beach"]),
            _trip(2, date(2025, 2, 1), date(2025, 2, 2), ["family"]),
        ]
        result = await service.get_insights(tags=["Family", "BEACH"])
        assert result.tags == ["family", "beach"] and result.totals.trips == 1
        assert [t.id for t in service._costs.get_trip_spends.await_args.args[0]] == [1]
        # Stays and visits of every trip are read, so "new" cities are judged against all of them.
        assert service._repo.get_stays.await_args.args[0] == [1, 2]

    async def test_started_only_by_default(self, service):
        service._repo.get_trips.return_value = []
        result = await service.get_insights()
        assert service._repo.get_trips.await_args.args[0] is False
        assert result.include_upcoming is False

    async def test_include_upcoming_is_passed_on(self, service):
        service._repo.get_trips.return_value = []
        assert (await service.get_insights(include_upcoming=True)).include_upcoming is True
        assert service._repo.get_trips.await_args.args[0] is True


class _Stop(Exception):
    pass


class _Capture:
    def __init__(self):
        self.statement = None

    async def scalars(self, stmt):
        self.statement = stmt
        raise _Stop

    async def execute(self, stmt):
        self.statement = stmt
        raise _Stop


async def _sql(call) -> str:
    session = _Capture()
    try:
        await call(TravelInsightsRepository(session))
    except _Stop:
        pass
    return str(session.statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


class TestInsightsSql:
    async def test_started_trips_only_unless_upcoming_are_included(self):
        assert "travel.trips.start_date <= '2026-11-30'" in await _sql(lambda r: r.get_trips(False, TODAY))
        assert "WHERE" not in await _sql(lambda r: r.get_trips(True, TODAY))

    async def test_stays_join_the_city_for_its_country(self):
        sql = await _sql(lambda r: r.get_stays([1, 2]))
        assert "location.cities.country_id" in sql and "travel.stays.trip_id IN (1, 2)" in sql

    async def test_only_visited_visits(self):
        sql = await _sql(lambda r: r.get_visited_visits([1]))
        assert "travel.visits.status = 'visited'" in sql and "location.cities.country_id" in sql

    async def test_leg_modes(self):
        assert "travel.legs.trip_id IN (3)" in await _sql(lambda r: r.get_leg_modes([3]))

    async def test_no_trips_do_not_touch_the_db(self):
        session = _Capture()
        repo = TravelInsightsRepository(session)
        assert await repo.get_stays([]) == [] and await repo.get_visited_visits([]) == [] and await repo.get_leg_modes([]) == []
        assert session.statement is None


class TestInsightsRoute:
    @pytest.fixture
    def service(self):
        import app.dependencies as deps
        from app.main import app

        svc = AsyncMock()
        svc.get_insights.return_value = TravelInsights(include_upcoming=False, tags=[], years=[], totals={"trips": 0})
        app.dependency_overrides[deps.get_travel_insights_service] = lambda: svc
        yield svc
        app.dependency_overrides.clear()

    def test_passes_the_filters(self, service):
        from app.main import app

        response = TestClient(app).get("/travel/trips/insights?include_upcoming=true&tag=family&tag=work", headers=AUTH)
        assert response.status_code == 200
        assert service.get_insights.await_args.args == (True, ["family", "work"])
        assert response.json()["totals"]["trips"] == 0

    def test_defaults(self, service):
        from app.main import app

        TestClient(app).get("/travel/trips/insights", headers=AUTH)
        assert service.get_insights.await_args.args == (False, None)

    def test_requires_a_token(self, service):
        from app.main import app

        assert TestClient(app).get("/travel/trips/insights").status_code in (401, 403)
