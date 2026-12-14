"""Weather for a trip's cities: the forecast when the trip is near, else last year's same dates. Pure helpers, no DB."""
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from pydantic import BaseModel

from app.features.travel.settings_schemas import (
    DEFAULT_COLD_C, DEFAULT_HOT_C, DEFAULT_MIXED_PROB, DEFAULT_RAIN_MM, DEFAULT_WET_PROB, DEFAULT_WINDY_KMH,
)

logger = logging.getLogger(__name__)

# Open-Meteo forecasts reach 16 days, with nulls on the last ones; stay safely inside.
FORECAST_HORIZON_DAYS = 14

# "actual": archive values of a finished trip; "mixed": a finished trip holding more than one kind of day.
ForecastMode = Literal["forecast", "climate", "actual", "mixed", "none"]


# "ok": has values; "no_data": the weather service was asked and had none yet (asked again on the next local day);
# "out_of_range": too far ahead for the forecast, not asked until the day is within reach.
DayStatus = Literal["ok", "no_data", "out_of_range"]


# One label per day, first match wins: wet, hot, cold, mixed, else good. `windy` is a modifier on top.
DayLabel = Literal["good", "mixed", "wet", "hot", "cold"]
# "probability": from the rain probability (forecasts). "precip_mm": last year's or actual days have no probability,
# so wet comes from the precipitation and there is no "mixed".
LabelBasis = Literal["probability", "precip_mm"]
DAY_PARTS = {"am": (6, 12), "pm": (12, 18), "eve": (18, 23)}


@dataclass(frozen=True)
class WeatherLimits:
    """The travel settings that turn numbers into labels."""
    rain_mm: float = DEFAULT_RAIN_MM
    wet_prob: int = DEFAULT_WET_PROB
    mixed_prob: int = DEFAULT_MIXED_PROB
    windy_kmh: float = DEFAULT_WINDY_KMH
    hot_c: float = DEFAULT_HOT_C
    cold_c: float = DEFAULT_COLD_C

    @classmethod
    def from_settings(cls, settings) -> "WeatherLimits":
        return cls(settings.rain_mm, settings.wet_prob, settings.mixed_prob, settings.windy_kmh, settings.hot_c, settings.cold_c)


class ForecastDay(BaseModel):
    date: date
    min_c: float | None
    max_c: float | None
    precip_mm: float | None
    rain: bool
    status: DayStatus = "ok"
    feels_min_c: float | None = None
    feels_max_c: float | None = None
    # Highest rain probability (%) of the day and of morning (06-12), afternoon (12-18) and evening (18-23); null for
    # climate and actual days.
    precip_prob_max: int | None = None
    precip_prob_am: int | None = None
    precip_prob_pm: int | None = None
    precip_prob_eve: int | None = None
    wind_max_kmh: float | None = None
    sunrise: time | None = None
    sunset: time | None = None
    # null while the day has no values
    label: DayLabel | None = None
    label_basis: LabelBasis | None = None
    windy: bool = False
    # Label of each day-part that has a probability: {"am": "wet", ...} (good, mixed or wet only).
    part_labels: dict[str, DayLabel] = {}


class CityForecast(BaseModel):
    city: str
    days: list[ForecastDay]


class TripForecast(BaseModel):
    trip_id: int
    mode: ForecastMode
    available: bool
    message: str | None = None
    # The trip is over: the saved snapshot is shown and Open-Meteo is no longer asked.
    finished: bool = False
    # When the newest day shown was fetched; older than today means the weather service could not be reached.
    as_of: date | None = None
    cities: list[CityForecast] = []


def pick_mode(start: date, today: date) -> ForecastMode:
    return "forecast" if start <= today + timedelta(days=FORECAST_HORIZON_DAYS) else "climate"


def a_year_earlier(day: date) -> date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 Feb
        return day.replace(year=day.year - 1, day=28)


def probability_label(prob: int | None, limits: WeatherLimits) -> DayLabel | None:
    if prob is None:
        return None
    return "wet" if prob > limits.wet_prob else "mixed" if prob > limits.mixed_prob else "good"


def label_day(
    max_c: float | None, feels_max_c: float | None, precip_mm: float | None, prob_max: int | None,
    wind_kmh: float | None, limits: WeatherLimits,
) -> tuple[DayLabel | None, LabelBasis | None, bool]:
    """(label, basis, windy) for a day, from fixed rules; (None, None, False) when the day has no temperatures."""
    if max_c is None:
        return None, None, False
    windy = wind_kmh is not None and wind_kmh > limits.windy_kmh
    by_prob = probability_label(prob_max, limits)
    basis: LabelBasis = "probability" if prob_max is not None else "precip_mm"
    wet = by_prob == "wet" if by_prob else (precip_mm or 0) >= limits.rain_mm
    feels = feels_max_c if feels_max_c is not None else max_c
    if wet:
        return "wet", basis, windy
    if max_c >= limits.hot_c:
        return "hot", basis, windy
    if feels < limits.cold_c:
        return "cold", basis, windy
    return ("mixed" if by_prob == "mixed" else "good"), basis, windy


def forecast_day(row, limits: WeatherLimits) -> ForecastDay:
    """A saved `TripWeather` row as a forecast day with its labels. `row` has the table's attributes."""
    label, basis, windy = label_day(row.max_c, row.feels_max_c, row.precip_mm, row.precip_prob_max, row.wind_max_kmh, limits)
    parts = {"am": row.precip_prob_am, "pm": row.precip_prob_pm, "eve": row.precip_prob_eve}
    return ForecastDay(
        date=row.day, min_c=row.min_c, max_c=row.max_c, precip_mm=row.precip_mm,
        rain=(row.precip_mm or 0) >= limits.rain_mm, status="ok" if row.max_c is not None else "no_data",
        feels_min_c=row.feels_min_c, feels_max_c=row.feels_max_c, precip_prob_max=row.precip_prob_max,
        precip_prob_am=row.precip_prob_am, precip_prob_pm=row.precip_prob_pm, precip_prob_eve=row.precip_prob_eve,
        wind_max_kmh=row.wind_max_kmh, sunrise=row.sunrise, sunset=row.sunset,
        label=label, label_basis=basis, windy=windy,
        part_labels={k: probability_label(v, limits) for k, v in parts.items() if v is not None},
    )


def day_part_probabilities(hourly: dict[str, Any] | None) -> dict[date, dict[str, int]]:
    """Open-Meteo's hourly rain probability (local times) as the highest value of each day-part, by day."""
    out: dict[date, dict[str, int]] = {}
    times, probs = (hourly or {}).get("time") or [], (hourly or {}).get("precipitation_probability") or []
    for stamp, prob in zip(times, probs):
        if prob is None:
            continue
        moment = datetime.fromisoformat(stamp)
        for part, (start, end) in DAY_PARTS.items():
            if start <= moment.hour < end:
                parts = out.setdefault(moment.date(), {})
                parts[part] = max(parts.get(part, 0), int(prob))
    return out


def _local_time(stamp: str | None) -> time | None:
    return datetime.fromisoformat(stamp).time().replace(second=0, microsecond=0) if stamp else None


def rows_from_daily(daily: dict[str, Any], dates: list[date]) -> list[dict[str, Any]]:
    """Open-Meteo's column-wise `daily` block (plus `hourly` for forecasts) as `trip_weather` column values, one per
    date, labelled with the trip's own dates (last year's values shown on this year's days)."""
    parts = day_part_probabilities(daily.get("hourly"))
    # Hourly values are keyed by the day Open-Meteo answered for, which is `daily["time"]`, not the trip's date.
    answered = [date.fromisoformat(t) for t in daily.get("time") or []]

    def at(name: str, i: int):
        values = daily.get(name) or []
        return values[i] if i < len(values) else None

    rows = []
    for i, day in enumerate(dates):
        day_parts = parts.get(answered[i], {}) if i < len(answered) else {}
        prob = at("precipitation_probability_max", i)
        rows.append({
            "day": day, "min_c": at("temperature_2m_min", i), "max_c": at("temperature_2m_max", i),
            "precip_mm": at("precipitation_sum", i),
            "feels_min_c": at("apparent_temperature_min", i), "feels_max_c": at("apparent_temperature_max", i),
            "precip_prob_max": int(prob) if prob is not None else None,
            "precip_prob_am": day_parts.get("am"), "precip_prob_pm": day_parts.get("pm"), "precip_prob_eve": day_parts.get("eve"),
            "wind_max_kmh": at("windspeed_10m_max", i),
            "sunrise": _local_time(at("sunrise", i)), "sunset": _local_time(at("sunset", i)),
        })
    return rows
