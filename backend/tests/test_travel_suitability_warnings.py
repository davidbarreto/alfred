from datetime import date, datetime, timezone
from types import SimpleNamespace

from travel_city_helpers import city_ref
from app.features.travel.travelers.schemas import TravelerRead
from app.features.travel.trips.forecast import WeatherLimits, forecast_day
from app.features.travel.trips.suitability_warnings import SuitabilityLimits, find_suitability_warnings
from app.features.travel.visits.schemas import VisitPlace, VisitRead

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
LIMITS = SuitabilityLimits(senior_age=75, day_effort_limit=6)
CITY = city_ref("Beta")


def _person(label, age=None, needs=()):
    return TravelerRead(
        id=1, trip_id=1, label=label, age=age, birth_year=None, age_on_trip=age, needs=list(needs),
        created_at=NOW, updated_at=NOW,
    )


def _visit(id=1, day=10, status="planned", **demands):
    place = VisitPlace(
        id=id, kind="museum", name="Museum Example", city=CITY, maps_url=None, latitude=None, longitude=None, **demands,
    )
    return VisitRead(
        id=id, place_id=id, place=place, trip_id=1, trip_name="T", status=status,
        visit_date=date(2026, 3, day) if day else None, visit_time=None, notes=None, grade=None,
        created_at=NOW, updated_at=NOW,
    )


def _day(day=10, rain=False, max_c=20.0, windy=False):
    """A stored day labelled the way the service labels it, with the default limits."""
    row = SimpleNamespace(
        day=date(2026, 3, day), min_c=10, max_c=max_c, precip_mm=5 if rain else 0, feels_min_c=None, feels_max_c=None,
        precip_prob_max=None, precip_prob_am=None, precip_prob_pm=None, precip_prob_eve=None,
        wind_max_kmh=50 if windy else 10, sunrise=None, sunset=None,
    )
    return {(CITY.id, date(2026, 3, day)): forecast_day(row, WeatherLimits())}


def _run(visits, people, weather=None):
    return find_suitability_warnings(visits, people, weather or {}, LIMITS)


def _kinds(warnings):
    return [w.kind for w in warnings]


class TestAgeRestricted:
    def test_a_younger_traveller_is_a_blocker_naming_them(self):
        [w] = _run([_visit(min_age=18)], [_person("child", 9), _person("parent", 40)])
        assert (w.kind, w.severity, w.visit_id) == ("visit_age_restricted", "blocker", 1)
        assert "child" in w.message and "parent" not in w.message

    def test_old_enough_does_not_fire(self):
        assert _run([_visit(min_age=8)], [_person("child", 8)]) == []

    def test_unknown_age_or_unknown_limit_never_fires(self):
        assert _run([_visit(min_age=18)], [_person("someone")]) == []
        assert _run([_visit()], [_person("child", 3)]) == []


class TestAccess:
    def test_not_step_free_with_a_wheelchair_is_a_blocker(self):
        [w] = _run([_visit(step_free=False)], [_person("grandmother", needs=["wheelchair"])])
        assert (w.kind, w.severity) == ("visit_not_step_free", "blocker")

    def test_step_free_or_unknown_or_no_wheelchair_does_not_fire(self):
        people = [_person("grandmother", needs=["wheelchair"])]
        assert _run([_visit(step_free=True)], people) == []
        assert _run([_visit()], people) == []
        assert _run([_visit(step_free=False)], [_person("child", 4, ["stroller"])]) == []

    def test_no_stroller_is_a_warning(self):
        [w] = _run([_visit(stroller_ok=False)], [_person("baby", 1, ["stroller"])])
        assert (w.kind, w.severity) == ("visit_no_stroller", "warning")

    def test_stroller_ok_or_unknown_does_not_fire(self):
        people = [_person("baby", 1, ["stroller"])]
        assert _run([_visit(stroller_ok=True)], people) == []
        assert _run([_visit()], people) == []


class TestHighEffort:
    def test_limited_walking_young_and_senior_travellers_are_named(self):
        people = [_person("walker", 50, ["limited_walking"]), _person("toddler", 4), _person("grandfather", 80), _person("adult", 35)]
        [w] = _run([_visit(effort="high")], people)
        assert w.kind == "visit_high_effort"
        assert all(name in w.message for name in ("walker", "toddler", "grandfather")) and "adult" not in w.message

    def test_not_high_effort_or_nobody_affected_does_not_fire(self):
        assert _run([_visit(effort="medium")], [_person("walker", needs=["no_stairs"])]) == []
        assert _run([_visit(effort="high")], [_person("adult", 35)]) == []
        assert _run([_visit()], [_person("walker", needs=["no_stairs"])]) == []

    def test_unknown_age_is_not_assumed_young_or_old(self):
        assert _run([_visit(effort="high")], [_person("someone")]) == []


class TestWeatherExposed:
    def test_outdoor_on_a_rainy_day_fires(self):
        [w] = _run([_visit(exposure="outdoor")], [_person("adult", 35)], _day(rain=True))
        assert w.kind == "visit_weather_exposed" and "rain" in w.message

    def test_outdoor_on_a_windy_day_fires(self):
        [w] = _run([_visit(exposure="outdoor")], [], _day(windy=True))
        assert "wind" in w.message and "rain" not in w.message

    def test_indoor_covered_or_dry_does_not_fire(self):
        assert _run([_visit(exposure="indoor")], [], _day(rain=True)) == []
        assert _run([_visit(exposure="covered")], [], _day(rain=True)) == []
        assert _run([_visit(exposure="outdoor")], [], _day(rain=False)) == []

    def test_no_forecast_or_unknown_exposure_never_fires(self):
        assert _run([_visit(exposure="outdoor")], [_person("baby", 1)], {}) == []
        assert _run([_visit()], [], _day(rain=True)) == []

    def test_a_hot_day_only_warns_for_the_sensitive(self):
        hot = _day(max_c=35)
        assert _run([_visit(exposure="outdoor")], [_person("adult", 35)], hot) == []
        for person in (_person("baby", 2), _person("sun", 30, ["heat_sensitive"]), _person("grandfather", 80)):
            [w] = _run([_visit(exposure="outdoor")], [person], hot)
            assert "heat" in w.message and person.label in w.message

    def test_a_cold_day_warns_for_the_young_and_old_only(self):
        cold = _day(max_c=2)
        assert _run([_visit(exposure="outdoor")], [_person("adult", 35)], cold) == []
        [w] = _run([_visit(exposure="outdoor")], [_person("baby", 2)], cold)
        assert "cold" in w.message

    def test_weather_of_another_day_or_city_is_ignored(self):
        assert _run([_visit(day=11, exposure="outdoor")], [], _day(day=10, rain=True)) == []

    def test_undated_visit_is_skipped(self):
        assert _run([_visit(day=None, exposure="outdoor")], [], _day(rain=True)) == []


class TestDayEffort:
    def test_a_day_over_the_limit_warns_once_with_the_date(self):
        visits = [_visit(1, effort="high"), _visit(2, effort="high"), _visit(3, effort="low")]
        [w] = _run(visits, [_person("adult", 35)])
        assert (w.kind, w.day, w.visit_id) == ("day_effort_high", date(2026, 3, 10), None)
        assert "7" in w.message

    def test_at_the_limit_does_not_fire(self):
        assert _run([_visit(1, effort="high"), _visit(2, effort="high")], [_person("adult", 35)]) == []

    def test_limited_walking_or_a_young_child_lowers_the_limit(self):
        visits = [_visit(1, effort="high"), _visit(2, effort="high")]
        assert "day_effort_high" in _kinds(_run(visits, [_person("walker", 50, ["limited_walking"])]))
        assert "day_effort_high" in _kinds(_run(visits, [_person("child", 4)]))

    def test_days_count_apart_and_unknown_effort_counts_nothing(self):
        visits = [_visit(1, day=10, effort="high"), _visit(2, day=11, effort="high"), _visit(3, day=10), _visit(4, day=10)]
        assert "day_effort_high" not in _kinds(_run(visits, [_person("child", 4)]))

    def test_missed_visits_do_not_count(self):
        visits = [_visit(1, effort="high"), _visit(2, effort="high"), _visit(3, effort="high", status="missed")]
        assert _run(visits, []) == []
