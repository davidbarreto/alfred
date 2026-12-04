from datetime import date
from typing import Annotated

from fastapi import HTTPException, Query, status
from pydantic import BaseModel

from app.features.metrics.series.schemas import SeriesKind


class GroupStat(BaseModel):
    """Aggregates of one group. Percentiles are null for count series (there is nothing to measure)."""

    key: str
    label: str
    n: int
    median: float | None = None
    p90: float | None = None
    mean: float | None = None
    min: float | None = None
    max: float | None = None
    low_confidence: bool = False


class MetricTrend(BaseModel):
    days: int
    recent: GroupStat
    previous: GroupStat


class MetricStats(BaseModel):
    series: str
    kind: SeriesKind
    unit: str | None
    sample_threshold: int
    # Closed duration entries longer than the stale cap: kept in the database, left out of every number here.
    excluded_over_cap: int
    overall: GroupStat
    by_tag: list[GroupStat]
    by_hour: list[GroupStat]
    by_weekday: list[GroupStat]
    by_weather: list[GroupStat]
    trend: MetricTrend
    best_tag: GroupStat | None = None
    best_hour: GroupStat | None = None


class DailyPoint(BaseModel):
    """One local calendar day. `total` and `mean` are null for count series (only `n` is meaningful)."""

    date: date
    n: int
    total: float | None = None
    mean: float | None = None


class MetricDaily(BaseModel):
    series: str
    kind: SeriesKind
    unit: str | None
    points: list[DailyPoint]


class MetricStatsFilters:
    def __init__(
        self,
        tag: Annotated[str | None, Query()] = None,
        days: Annotated[int | None, Query(ge=1, le=3650)] = None,
        from_date: Annotated[date | None, Query(description="First local day, inclusive; wins over `days`")] = None,
        to_date: Annotated[date | None, Query(description="Last local day, inclusive; wins over `days`")] = None,
    ):
        if from_date and to_date and from_date > to_date:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="from_date is after to_date")
        self.tag = tag
        self.days = days
        self.from_date = from_date
        self.to_date = to_date
