import logging
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.features.metrics.entries.service import STALE_AFTER
from app.features.metrics.series.repository import MetricSeriesRepository
from app.features.metrics.stats.repository import GroupBy, MetricStatsRepository, StatRow
from app.features.metrics.settings.schemas import DEFAULT_MIN_SAMPLES
from app.features.metrics.settings.service import MetricsSettingsService
from app.features.metrics.stats.schemas import DailyPoint, GroupStat, MetricDaily, MetricStats, MetricTrend

logger = logging.getLogger(__name__)

_WEEKDAYS = {"1": "Mon", "2": "Tue", "3": "Wed", "4": "Thu", "5": "Fri", "6": "Sat", "7": "Sun"}
_WEATHER_ORDER = {"dry": 0, "rain": 1, "unknown": 2}
_MAX_DURATION_S = int(STALE_AFTER.total_seconds())


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _window(
    days: int | None, from_date: date | None, to_date: date | None, tz: str, now: datetime
) -> tuple[datetime | None, datetime | None]:
    """The [since, until) UTC bounds of a view: local-day dates win over a rolling `days` window.

    `from_date` starts at its local midnight; `to_date` is inclusive, so the bound is the next local midnight.
    """
    if from_date is None and to_date is None:
        return (now - timedelta(days=days) if days else None), None
    zone = ZoneInfo(tz)

    def midnight(day: date) -> datetime:
        return datetime.combine(day, time.min, tzinfo=zone).astimezone(timezone.utc)

    return (
        midnight(from_date) if from_date else None,
        midnight(to_date + timedelta(days=1)) if to_date else None,
    )


def _label(group_by: GroupBy | None, key: str | None) -> str:
    if key is None:
        return "All"
    if group_by == "hour":
        return f"{int(key):02d}:00"
    if group_by == "weekday":
        return _WEEKDAYS.get(key, key)
    if group_by == "weather":
        return key.capitalize()
    return key


def _group_stat(
    row: StatRow, group_by: GroupBy | None, measured: bool, min_samples: int = DEFAULT_MIN_SAMPLES
) -> GroupStat:
    """Build a GroupStat; count series have no measure, so only `n` is meaningful there.

    A group with fewer than `min_samples` entries is returned but flagged, and never ranked as "best".
    """
    return GroupStat(
        key=row.key if row.key is not None else "all",
        label=_label(group_by, row.key),
        n=row.n,
        median=row.median if measured else None,
        p90=row.p90 if measured else None,
        mean=row.mean if measured else None,
        min=row.min if measured else None,
        max=row.max if measured else None,
        low_confidence=row.n < min_samples,
    )


def _best(groups: list[GroupStat]) -> GroupStat | None:
    """The fastest/lowest group among those with enough samples; needs at least two to be a comparison."""
    eligible = [g for g in groups if not g.low_confidence and g.median is not None]
    if len(eligible) < 2:
        return None
    return min(eligible, key=lambda g: g.median)  # type: ignore[arg-type, return-value]


class MetricStatsService:
    def __init__(self, session: AsyncSession):
        self._repo = MetricStatsRepository(session)
        self._series = MetricSeriesRepository(session)
        self._settings = MetricsSettingsService(session)

    async def get_stats(
        self,
        name: str,
        tag: str | None = None,
        days: int | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> MetricStats | None:
        series = await self._series.get_series_by_name(name)
        if series is None:
            logger.debug("Metric stats: series=%r not found", name)
            return None
        kind = series.kind
        measured = kind != "count"
        tz = get_settings().timezone
        now = _now()
        since, until = _window(days, from_date, to_date, tz, now)
        tuning = await self._settings.get()

        async def grouped(group_by: GroupBy) -> list[GroupStat]:
            rows = await self._repo.get_stats(
                series.id, kind, tz, _MAX_DURATION_S, group_by=group_by, since=since, until=until, tag=tag
            )
            return [_group_stat(row, group_by, measured, tuning.min_samples) for row in rows]

        async def overall(window_since: datetime | None, window_until: datetime | None = None) -> GroupStat:
            rows = await self._repo.get_stats(
                series.id, kind, tz, _MAX_DURATION_S, since=window_since, until=window_until, tag=tag
            )
            return _group_stat(rows[0], None, measured, tuning.min_samples)

        by_tag = sorted(await grouped("tag"), key=lambda g: (-g.n, g.label))
        by_hour = sorted(await grouped("hour"), key=lambda g: int(g.key))
        by_weekday = sorted(await grouped("weekday"), key=lambda g: int(g.key))
        by_weather = sorted(await grouped("weather"), key=lambda g: _WEATHER_ORDER.get(g.key, 9))
        trend_start = now - timedelta(days=tuning.trend_days)
        trend = MetricTrend(
            days=tuning.trend_days,
            recent=await overall(trend_start),
            previous=await overall(now - timedelta(days=2 * tuning.trend_days), trend_start),
        )
        excluded = await self._repo.count_over_cap(series.id, _MAX_DURATION_S, since, until) if kind == "duration" else 0
        logger.debug(
            "Metric stats: series=%r kind=%s tag=%r days=%s from=%s to=%s",
            series.name, kind, tag, days, from_date, to_date,
        )
        return MetricStats(
            series=series.name,
            kind=kind,
            unit=series.unit,
            sample_threshold=tuning.min_samples,
            excluded_over_cap=excluded,
            overall=await overall(since, until),
            by_tag=by_tag,
            by_hour=by_hour,
            by_weekday=by_weekday,
            by_weather=by_weather,
            trend=trend,
            best_tag=_best(by_tag) if kind == "duration" else None,
            best_hour=_best(by_hour) if kind == "duration" else None,
        )

    async def get_daily(
        self,
        name: str,
        tag: str | None = None,
        days: int | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> MetricDaily | None:
        series = await self._series.get_series_by_name(name)
        if series is None:
            logger.debug("Metric daily: series=%r not found", name)
            return None
        measured = series.kind != "count"
        tz = get_settings().timezone
        since, until = _window(days, from_date, to_date, tz, _now())
        rows = await self._repo.get_daily(series.id, series.kind, tz, _MAX_DURATION_S, since=since, until=until, tag=tag)
        logger.debug(
            "Metric daily: series=%r days=%s from=%s to=%s tag=%r points=%d",
            series.name, days, from_date, to_date, tag, len(rows),
        )
        return MetricDaily(
            series=series.name,
            kind=series.kind,
            unit=series.unit,
            points=[
                DailyPoint(date=r.day, n=r.n, total=r.total if measured else None, mean=r.mean if measured else None)
                for r in rows
            ],
        )
