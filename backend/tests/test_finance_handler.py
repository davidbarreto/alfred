from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from freezegun import freeze_time

from app.assistant.commands.handlers.finance import handle_finance
from app.features.finance.budgets.service import BudgetTargetService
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


def _real_budget_service(cycle_start_day=1):
    """The real BudgetTargetService with mocked repositories, so the handler is exercised
    against the service's actual signature (a mocked service hid a type mismatch)."""
    svc = BudgetTargetService.__new__(BudgetTargetService)
    svc._session = AsyncMock()
    svc._repo = AsyncMock()
    svc._repo.list_effective_tags.return_value = []
    svc._repo.list_effective.return_value = [MagicMock(category_id=1, amount=Decimal("300.00"))]
    svc._category_repo = AsyncMock()
    restaurant = MagicMock()
    restaurant.id = 1
    restaurant.name = "Restaurant"
    svc._category_repo.list.return_value = [restaurant]
    svc._tag_repo = AsyncMock()
    svc._txn_repo = AsyncMock()
    svc._txn_repo.get_spending_by_category.return_value = [(1, "Restaurant", Decimal("40.00"), 2)]
    svc._settings = AsyncMock()
    svc._settings.get_cycle_start_day.return_value = cycle_start_day
    return svc


class TestBudgetStatusWithRealService:
    @freeze_time("2026-12-11 12:00:00")
    async def test_without_period_uses_todays_cycle(self):
        svc = _real_budget_service(cycle_start_day=25)

        result = await _budget_status({}, svc)

        assert [r["category_name"] for r in result] == ["Restaurant"]
        # Today (11 Dec) falls in the cycle that started on 25 Nov.
        from_date, to_date = svc._txn_repo.get_spending_by_category.call_args[0][:2]
        assert (from_date, to_date) == (date(2026, 11, 25), date(2026, 12, 24))

    @pytest.mark.parametrize("period", ["2026-07", "2026-07-15"])
    async def test_with_period_uses_that_months_cycle(self, period):
        svc = _real_budget_service()

        result = await _budget_status({"period": period}, svc)

        assert result[0]["year_month"] == "2026-07-01"
        from_date, to_date = svc._txn_repo.get_spending_by_category.call_args[0][:2]
        assert (from_date, to_date) == (date(2026, 7, 1), date(2026, 7, 31))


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

    async def test_exact_amount_sets_both_bounds(self):
        transaction_service = AsyncMock()
        transaction_service.list.return_value = []

        await _run("transaction_list", {"amount": "42.50", "search": "hotel"}, transaction_service)

        filters = transaction_service.list.call_args.args[0]
        assert filters.min_amount == filters.max_amount == Decimal("42.50")
        assert filters.search == "hotel"

    async def test_amount_range(self):
        transaction_service = AsyncMock()
        transaction_service.list.return_value = []

        await _run("transaction_list", {"min_amount": "170", "max_amount": "180"}, transaction_service)

        filters = transaction_service.list.call_args.args[0]
        assert (filters.min_amount, filters.max_amount) == (Decimal("170"), Decimal("180"))

    async def test_negative_amount_matches_its_absolute_value(self):
        transaction_service = AsyncMock()
        transaction_service.list.return_value = []

        await _run("transaction_list", {"amount": "-42.50"}, transaction_service)

        filters = transaction_service.list.call_args.args[0]
        assert filters.min_amount == filters.max_amount == Decimal("42.50")

    @pytest.mark.parametrize("arguments", [
        {"amount": "abc"},
        {"min_amount": "lots"},
        {"amount": "10", "min_amount": "5"},
        {"min_amount": "20", "max_amount": "10"},
    ])
    async def test_bad_amount_filters_are_a_400(self, arguments):
        with pytest.raises(HTTPException) as exc:
            await _run("transaction_list", arguments)

        assert exc.value.status_code == 400


def _tag_service():
    from app.features.finance.transactions.schemas import (
        SpendingByTagResponse, TagPairItem, TagPairsResponse, TagSpendingItem,
    )

    svc = AsyncMock()
    svc.spending_by_tag.return_value = SpendingByTagResponse(
        items=[
            TagSpendingItem(tag_id=i, tag_name=f"tag{i}", total=Decimal(100 - i), transaction_count=2, share_pct=10.0)
            for i in range(1, 8)
        ],
        total_spend=Decimal("900.00"), tagged_total=Decimal("600.00"),
        untagged_total=Decimal("300.00"), untagged_count=4,
        from_date=date(2026, 1, 1), to_date=date(2026, 12, 31), currency="EUR",
    )
    svc.tag_pairs.return_value = TagPairsResponse(
        items=[
            TagPairItem(tag_a_id=1, tag_a="travel", tag_b_id=2, tag_b="rome", transaction_count=3, total=Decimal("90"),
                        a_with_b_pct=60.0, b_with_a_pct=100.0, overlap_pct=60.0, lift=2.0),
        ],
        from_date=date(2026, 1, 1), to_date=date(2026, 12, 31), currency="EUR",
    )
    return svc


async def _spending_tags(arguments, transaction_service):
    return await handle_finance(
        "spending_tags", arguments, transaction_service=transaction_service, account_service=AsyncMock(),
        budget_service=AsyncMock(), recurring_service=AsyncMock(), category_service=AsyncMock(),
    )


class TestSpendingTags:
    async def test_returns_top_tags_and_pairs_capped_at_top(self):
        svc = _tag_service()

        result = await _spending_tags({"period": "this year", "top_n": "3"}, svc)

        assert [t["tag_name"] for t in result["top_tags"]] == ["tag1", "tag2", "tag3"]
        assert result["tag_count"] == 7
        assert result["tag_pairs"][0]["b_with_a_pct"] == 100.0
        assert result["pair_count"] == 1
        assert (result["tagged_total"], result["untagged_count"]) == ("600.00", 4)
        assert result["from_date"] == "2026-01-01"
        filters = svc.spending_by_tag.call_args.args[0]
        assert (filters.period, filters.top_n, filters.currency) == ("this year", 3, "EUR")

    async def test_defaults_to_top_five_unscoped(self):
        svc = _tag_service()

        result = await _spending_tags({}, svc)

        assert len(result["top_tags"]) == 5
        filters = svc.tag_pairs.call_args.args[0]
        assert (filters.tags, filters.tags_mode, filters.top_n) == (None, "all", 5)

    async def test_scopes_to_tags_and_currency(self):
        svc = _tag_service()

        result = await _spending_tags({"tags": "travel, rome", "tags_mode": "any", "currency": "pln"}, svc)

        filters = svc.spending_by_tag.call_args.args[0]
        assert (filters.tags, filters.tags_mode, filters.currency) == (["travel", "rome"], "any", "PLN")
        assert result["scoped_to_tags"] == ["travel", "rome"]

    @pytest.mark.parametrize("arguments", [{"tags_mode": "none"}, {"top_n": "x"}, {"top_n": "0"}, {"top_n": "51"}])
    async def test_bad_input_is_a_400(self, arguments):
        with pytest.raises(HTTPException) as exc:
            await _spending_tags(arguments, _tag_service())
        assert exc.value.status_code == 400
