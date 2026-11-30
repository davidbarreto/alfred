import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.travel.insights.builder import build_insights
from app.features.travel.insights.repository import TravelInsightsRepository
from app.features.travel.insights.schemas import TravelInsights
from app.features.travel.tags.schemas import normalize_tags
from app.features.travel.transaction_links.service import TransactionLinkService
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)


class TravelInsightsService:
    def __init__(self, session: AsyncSession):
        self._repo = TravelInsightsRepository(session)
        self._costs = TransactionLinkService(session)

    async def get_insights(self, include_upcoming: bool = False, tags: list[str] | None = None) -> TravelInsights:
        """Per-year trips, days, nights, cities, countries, places, legs and spend. Started trips only unless
        `include_upcoming`; `tags` keeps the trips carrying every one of them (new cities and countries are still
        judged against every trip)."""
        wanted = normalize_tags(tags) or []
        today = local_today()
        trips = await self._repo.get_trips(include_upcoming, today)
        ids = [t.id for t in trips]
        shown = [t for t in trips if set(wanted) <= {tag.name.lower() for tag in t.tags}]
        insights = build_insights(
            trips,
            {t.id for t in shown},
            await self._repo.get_stays(ids),
            await self._repo.get_visited_visits(ids),
            await self._repo.get_leg_modes([t.id for t in shown]),
            await self._costs.get_trip_spends(shown),
            today,
            datetime.now(timezone.utc),
            include_upcoming,
            wanted,
        )
        logger.debug("Travel insights: trips=%d years=%d tags=%s", len(shown), len(insights.years), wanted)
        return insights
