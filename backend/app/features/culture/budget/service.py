"""The events budget: monthly tag budgets summed for the year, what was spent and what booked shows will cost."""
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.culture.budget.schemas import CultureBudgetRead
from app.features.culture.events.repository import EventRepository
from app.features.culture.settings.service import CultureSettingsService
from app.features.finance import cycle
from app.features.finance.budgets.repository import BudgetTargetRepository
from app.features.finance.settings.service import FinanceSettingsService
from app.features.finance.tags.repository import TagRepository
from app.features.finance.transactions.repository import TransactionRepository
from app.features.travel.profile.service import TravelProfileService
from app.features.travel.transaction_links.repository import TransactionLinkRepository
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")


class CultureBudgetService:
    def __init__(self, session: AsyncSession, travel: TravelProfileService | None = None) -> None:
        self._settings = CultureSettingsService(session)
        self._finance_settings = FinanceSettingsService(session)
        self._tags = TagRepository(session)
        self._budgets = BudgetTargetRepository(session)
        self._transactions = TransactionRepository(session)
        self._links = TransactionLinkRepository(session)
        self._events = EventRepository(session)
        self._travel = travel

    async def get_budget(self, year: int | None = None, include_travel: bool = False) -> CultureBudgetRead:
        year = year or local_today().year
        tag_name = (await self._settings.get()).budget_tag
        start_day = await self._finance_settings.get_cycle_start_day()
        # The year is its twelve budget months, January's to December's.
        cycles = [
            cycle.current_cycle_range(cycle.parse_year_month_reference(f"{year}-{month:02d}", start_day), start_day)
            for month in range(1, 13)
        ]
        result = CultureBudgetRead(year=year, tag=tag_name, from_date=cycles[0][0], to_date=cycles[-1][1])

        tag = await self._tags.get_tag_by_name(tag_name) if tag_name else None
        if tag is not None:
            monthly = []
            for first, last in cycles:
                targets = await self._budgets.list_effective_tags(
                    datetime.combine(first, time.min), datetime.combine(last + timedelta(days=1), time.min)
                )
                monthly += [t.amount for t in targets if t.tag_id == tag.id]
            if monthly:
                result.budget_eur = sum(monthly, Decimal(0)).quantize(_CENT)
            # No older tags passed: a charge also tagged travel still counts here, once.
            spent, _ = await self._transactions.get_tag_budget_spending(cycles[0][0], cycles[-1][1], tag.id, [])
            result.spent_eur = spent.quantize(_CENT)

        booked = await self._events.get_booked_between(cycles[0][0], cycles[-1][1])
        charged = await self._links.get_linked_ids("visit", [e.visit_id for e in booked]) if booked else set()
        uncharged = [e for e in booked if e.visit_id not in charged]
        result.committed_eur = sum((e.price_eur for e in uncharged if e.price_eur is not None), Decimal(0)).quantize(_CENT)
        result.unpriced_booked = sum(1 for e in uncharged if e.price_eur is None)
        if result.budget_eur is not None:
            result.left_eur = result.budget_eur - result.spent_eur - result.committed_eur
        if include_travel and self._travel is not None:
            result.travel = await self._travel.get_budget()
        logger.debug("Culture budget computed: year=%d committed_shows=%d", year, len(uncharged))
        return result
