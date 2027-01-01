from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.features.culture.budget.service import CultureBudgetService
from app.features.culture.settings.schemas import CultureSettingsRead


def _service(tag=SimpleNamespace(id=3), monthly=Decimal("20"), spent=Decimal("50"), booked=(), charged=()):
    service = CultureBudgetService(AsyncMock())
    for name in ("_settings", "_finance_settings", "_tags", "_budgets", "_transactions", "_links", "_events"):
        setattr(service, name, AsyncMock())
    service._settings.get.return_value = CultureSettingsRead()
    service._finance_settings.get_cycle_start_day.return_value = 25
    service._tags.get_tag_by_name.return_value = tag
    service._budgets.list_effective_tags.return_value = (
        [SimpleNamespace(tag_id=3, amount=monthly), SimpleNamespace(tag_id=9, amount=Decimal("999"))]
        if monthly is not None else []
    )
    service._transactions.get_tag_budget_spending.return_value = (spent, 0)
    service._events.get_booked_between.return_value = list(booked)
    service._links.get_linked_ids.return_value = set(charged)
    return service


def _booked(visit_id, price):
    return SimpleNamespace(visit_id=visit_id, price_eur=price)


class TestBudget:
    async def test_sums_the_months_and_takes_off_spent_and_committed(self):
        service = _service(
            booked=[_booked(1, Decimal("30")), _booked(2, Decimal("45")), _booked(3, None)], charged={2},
        )
        budget = await service.get_budget(2027)
        assert (budget.budget_eur, budget.spent_eur, budget.committed_eur) == (
            Decimal("240.00"), Decimal("50.00"), Decimal("30.00"),
        )
        assert budget.left_eur == Decimal("160.00") and budget.unpriced_booked == 1

    async def test_the_year_follows_the_budget_cycle_and_counts_shared_charges(self):
        service = _service()
        await service.get_budget(2027)
        assert service._transactions.get_tag_budget_spending.await_args.args == (
            date(2027, 1, 25), date(2028, 1, 24), 3, [],
        )

    async def test_no_budget_leaves_left_unknown(self):
        budget = await _service(monthly=None).get_budget(2027)
        assert budget.budget_eur is None and budget.left_eur is None

    async def test_no_tag_yet(self):
        budget = await _service(tag=None).get_budget(2027)
        assert budget.spent_eur == Decimal("0.00") and budget.budget_eur is None
