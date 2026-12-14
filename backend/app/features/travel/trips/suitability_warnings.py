"""Pure functions: warnings about visits that do not suit the people travelling or the weather. No DB or IO.

Unknown never warns: a traveller with no age is not assumed adult or child, and a place field left null is not
assumed to be a problem."""
from dataclasses import dataclass
from datetime import date

from app.features.travel.travelers.schemas import TravelerRead
from app.features.travel.trips.forecast import ForecastDay
from app.features.travel.trips.timeline import TripWarning
from app.features.travel.visits.schemas import VisitRead

# Under this age someone counts as a young child for effort and day load, under 3 for heat and cold.
CHILD_AGE = 6
TODDLER_AGE = 3

EFFORT_POINTS = {"low": 1, "medium": 2, "high": 3}
# Points taken off the day limit when someone has limited walking or is a young child.
_SLOW_GROUP_REDUCTION = 2


@dataclass(frozen=True)
class SuitabilityLimits:
    senior_age: int
    day_effort_limit: int
    hot_c: float
    cold_c: float


def _under(person: TravelerRead, age: int) -> bool:
    return person.age_on_trip is not None and person.age_on_trip < age


def _names(people: list[TravelerRead]) -> str:
    return ", ".join(p.label for p in people)


def _when(visit: VisitRead) -> str:
    return f"{visit.visit_date:%d %b}" + (f" {visit.visit_time:%H:%M}" if visit.visit_time else "")


def _weather_flags(day: ForecastDay | None, limits: SuitabilityLimits) -> tuple[bool, bool, bool]:
    """(wet, hot, cold) for a day; all false without a forecast, so unknown weather never warns."""
    if day is None:
        return False, False, False
    return (
        day.rain,
        day.max_c is not None and day.max_c >= limits.hot_c,
        day.max_c is not None and day.max_c < limits.cold_c,
    )


def find_suitability_warnings(
    visits: list[VisitRead],
    people: list[TravelerRead],
    weather: dict[tuple[int, date], ForecastDay],
    limits: SuitabilityLimits,
) -> list[TripWarning]:
    """Visits (planned and visited, missed ones ignored, undated ones skipped for the weather and day checks) that
    clash with who is going: age limits, access, effort, exposure to the day's weather, and a day that asks too much.

    `weather` maps (city id, day) to the stored forecast day."""
    active = [v for v in visits if v.status != "missed"]
    warnings: list[TripWarning] = []
    senior = [p for p in people if p.age_on_trip is not None and p.age_on_trip >= limits.senior_age]
    young = [p for p in people if _under(p, CHILD_AGE)]

    for visit in active:
        place, name = visit.place, visit.place.name
        label = f"{name} ({_when(visit)})" if visit.visit_date else name
        if place.min_age is not None:
            too_young = [p for p in people if _under(p, place.min_age)]
            if too_young:
                warnings.append(TripWarning(
                    kind="visit_age_restricted", visit_id=visit.id, severity="blocker",
                    message=f"{label} is for ages {place.min_age}+ and {_names(too_young)} is younger",
                ))
        if place.step_free is False:
            chair = [p for p in people if "wheelchair" in p.needs]
            if chair:
                warnings.append(TripWarning(
                    kind="visit_not_step_free", visit_id=visit.id, severity="blocker",
                    message=f"{label} is not step-free and {_names(chair)} uses a wheelchair",
                ))
        if place.stroller_ok is False:
            strollers = [p for p in people if "stroller" in p.needs]
            if strollers:
                warnings.append(TripWarning(
                    kind="visit_no_stroller", visit_id=visit.id,
                    message=f"{label} does not allow strollers and {_names(strollers)} needs one",
                ))
        if place.effort == "high":
            tired = [p for p in people if {"limited_walking", "no_stairs"} & set(p.needs)]
            tired += [p for p in young + senior if p not in tired]
            if tired:
                warnings.append(TripWarning(
                    kind="visit_high_effort", visit_id=visit.id,
                    message=f"{label} is a lot of walking, stairs or hills for {_names(tired)}",
                ))
        if place.exposure == "outdoor" and visit.visit_date is not None:
            wet, hot, cold = _weather_flags(weather.get((place.city.id, visit.visit_date)), limits)
            fragile = [p for p in people if "heat_sensitive" in p.needs or _under(p, TODDLER_AGE)]
            fragile += [p for p in senior if p not in fragile]
            reasons = ["rain"] if wet else []
            if fragile and hot:
                reasons.append(f"heat, hard on {_names(fragile)}")
            if fragile and cold:
                reasons.append(f"cold, hard on {_names(fragile)}")
            if reasons:
                warnings.append(TripWarning(
                    kind="visit_weather_exposed", visit_id=visit.id,
                    message=f"{label} is outdoors and the forecast says {' and '.join(reasons)}",
                ))

    warnings.extend(_day_effort_warnings(active, people, limits))
    return warnings


def _day_effort_warnings(visits: list[VisitRead], people: list[TravelerRead], limits: SuitabilityLimits) -> list[TripWarning]:
    """Days whose visits add up to more effort than the limit, which is lower with limited walking or a young child."""
    slow = [p for p in people if "limited_walking" in p.needs or _under(p, CHILD_AGE)]
    limit = max(limits.day_effort_limit - (_SLOW_GROUP_REDUCTION if slow else 0), 1)
    points: dict[date, int] = {}
    for visit in visits:
        if visit.visit_date is not None and visit.place.effort in EFFORT_POINTS:
            points[visit.visit_date] = points.get(visit.visit_date, 0) + EFFORT_POINTS[visit.place.effort]
    reason = f", with {_names(slow)} in the group" if slow else ""
    return [
        TripWarning(
            kind="day_effort_high", day=day,
            message=f"{day:%d %b} adds up to {total} effort points (limit {limit}{reason})",
        )
        for day, total in sorted(points.items())
        if total > limit
    ]
