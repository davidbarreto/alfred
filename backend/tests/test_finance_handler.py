from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.assistant.commands.handlers.finance import handle_finance
from app.features.finance.budgets.schemas import CategoryBudgetStatus, TagBudgetStatus
from app.features.finance.transactions.schemas import TransactionBulkEditResult


async def _budget_status(arguments, budget_service, category_service=None):
    return await handle_finance(
        "budget_status",
        arguments,
        transaction_service=AsyncMock(),
        account_service=AsyncMock(),
        budget_service=budget_service,
        recurring_service=AsyncMock(),
        category_service=category_service or AsyncMock(),
    )


@pytest.fixture
def budget_service():
    svc = AsyncMock()
    svc.get_status.return_value = [
        CategoryBudgetStatus(
            category_id=1, category_name="Restaurant", year_month=date(2026, 7, 1),
            limit_amount=Decimal("300.00"), spent=Decimal("40.00"),
        )
    ]
    svc.get_tag_status.return_value = [
        TagBudgetStatus(
            tag_id=5, tag_name="Travel", year_month=date(2026, 7, 1),
            limit_amount=Decimal("1500.00"), spent=Decimal("200.00"),
        )
    ]
    return svc


class TestBudgetStatus:
    async def test_lists_category_budgets_followed_by_tag_budgets(self, budget_service):
        result = await _budget_status({}, budget_service)

        assert [r.get("category_name") or r.get("tag_name") for r in result] == ["Restaurant", "Travel"]

    async def test_category_filter_returns_only_that_category(self, budget_service):
        category = MagicMock()
        category.id = 1
        category.name = "Restaurant"
        category_service = MagicMock()
        category_service.list = AsyncMock(return_value=[category])

        result = await _budget_status({"category": "Restaurant"}, budget_service, category_service)

        assert [r["category_id"] for r in result] == [1]
        budget_service.get_tag_status.assert_not_called()


def _txn_read(txn_id: int, tags: list[str], currency: str = "EUR"):
    txn = MagicMock()
    txn.id = txn_id
    txn.date = datetime(2025, 12, 5)
    txn.currency = currency
    txn.description = None
    txn.merchant = "Some Shop"
    txn.bank_description = "SOME SHOP 1"
    txn.tags = tags
    return txn


async def _run(command, arguments, transaction_service=None, bulk_edit_service=None):
    return await handle_finance(
        command,
        arguments,
        transaction_service=transaction_service or AsyncMock(),
        account_service=AsyncMock(),
        budget_service=AsyncMock(),
        recurring_service=AsyncMock(),
        category_service=AsyncMock(),
        bulk_edit_service=bulk_edit_service,
    )


class TestTransactionTag:
    async def test_removes_only_the_named_tags_and_returns_the_tags_after(self):
        transaction_service = AsyncMock()
        transaction_service.get.side_effect = [
            _txn_read(1, ["travel", "poland", "food"]), _txn_read(2, ["travel", "poland"]),
            _txn_read(1, ["food"]), _txn_read(2, []),
        ]
        bulk_edit_service = AsyncMock()
        bulk_edit_service.apply.return_value = TransactionBulkEditResult(changed_count=2, revert=[])

        result = await _run("transaction_tag", {"ids": "1, #2", "remove": "Travel, Poland"}, transaction_service, bulk_edit_service)

        request = bulk_edit_service.apply.call_args.args[0]
        assert request.transaction_ids == [1, 2]
        assert request.changes.remove_tags == ["travel", "poland"] and request.changes.add_tags == []
        assert result["changed"] == 2
        assert [(t["id"], t["tags"]) for t in result["transactions"]] == [(1, ["food"]), (2, [])]

    async def test_adds_and_removes_in_one_call(self):
        transaction_service = AsyncMock()
        transaction_service.get.return_value = _txn_read(7, ["krakow"])
        bulk_edit_service = AsyncMock()
        bulk_edit_service.apply.return_value = TransactionBulkEditResult(changed_count=1, revert=[])

        await _run("transaction_tag", {"ids": "7", "add": "krakow", "remove": "warsaw"}, transaction_service, bulk_edit_service)

        changes = bulk_edit_service.apply.call_args.args[0].changes
        assert changes.add_tags == ["krakow"] and changes.remove_tags == ["warsaw"]

    async def test_unknown_id_is_a_404_and_nothing_changes(self):
        transaction_service = AsyncMock()
        transaction_service.get.side_effect = [_txn_read(1, []), None]
        bulk_edit_service = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await _run("transaction_tag", {"ids": "1,99", "remove": "travel"}, transaction_service, bulk_edit_service)

        assert exc.value.status_code == 404 and "99" in exc.value.detail
        bulk_edit_service.apply.assert_not_called()

    @pytest.mark.parametrize("arguments", [
        {"ids": "1"},
        {"ids": "", "remove": "travel"},
        {"ids": "1,abc", "remove": "travel"},
        {"ids": "1", "add": "travel", "remove": "Travel"},
    ])
    async def test_bad_input_is_a_400(self, arguments):
        bulk_edit_service = AsyncMock()

        with pytest.raises(HTTPException) as exc:
            await _run("transaction_tag", arguments, bulk_edit_service=bulk_edit_service)

        assert exc.value.status_code == 400
        bulk_edit_service.apply.assert_not_called()


class TestTransactionListFilters:
    async def test_passes_currency_and_tags_filters(self):
        transaction_service = AsyncMock()
        transaction_service.list.return_value = []

        await _run("transaction_list", {"currency": "pln", "tags": "poland, travel", "tags_mode": "any"}, transaction_service)

        filters = transaction_service.list.call_args.args[0]
        assert filters.currency == "PLN" and filters.tags == ["poland", "travel"] and filters.tags_mode == "any"

    async def test_without_filters_leaves_them_unset(self):
        transaction_service = AsyncMock()
        transaction_service.list.return_value = []

        await _run("transaction_list", {}, transaction_service)

        filters = transaction_service.list.call_args.args[0]
        assert filters.currency is None and filters.tags is None and filters.tags_mode == "all"

    async def test_unknown_tags_mode_is_a_400(self):
        with pytest.raises(HTTPException) as exc:
            await _run("transaction_list", {"tags": "poland", "tags_mode": "some"})

        assert exc.value.status_code == 400
