from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from app.features.finance.affordability.service import AffordabilityService
from app.features.finance.projection.schemas import PurchaseEffect

D = Decimal


def _wish(name, price):
    wish = MagicMock(estimated_price=price)
    wish.name = name
    return wish


async def test_wishlist_is_checked_item_by_item_and_ordered_by_verdict_then_price():
    service = AffordabilityService.__new__(AffordabilityService)
    service._shopping = AsyncMock()
    service._projection = AsyncMock()
    service._shopping.list_wishes.return_value = [_wish("Big", D("900")), _wish("None", None), _wish("Small", D("20")), _wish("Mid", D("90"))]
    service._projection.compare_purchases.return_value = ([
        PurchaseEffect(name="Big", price=D("900"), verdict="delays", delays=[]),
        PurchaseEffect(name="None", price=None, verdict="unpriced", delays=[]),
        PurchaseEffect(name="Small", price=D("20"), verdict="fits", delays=[]),
        PurchaseEffect(name="Mid", price=D("90"), verdict="fits", delays=[]),
    ], ["a note"])

    result = await service.wishlist()

    service._projection.compare_purchases.assert_awaited_once_with([("Big", D("900")), ("None", None), ("Small", D("20")), ("Mid", D("90"))])
    assert [i.name for i in result.items] == ["Small", "Mid", "Big", "None"]
    assert result.notes == ["a note"]
