from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

from app.features.finance.installment_plans.schemas import InstallmentPlanCreate
from app.features.finance.installment_plans.service import InstallmentPlanService


def _plan(**kwargs):
    from unittest.mock import MagicMock

    p = MagicMock()
    p.id = kwargs.get("id", 1)
    p.account_id = kwargs.get("account_id", 1)
    p.description = kwargs.get("description", "COMPRA IKEA")
    p.total_installments = kwargs.get("total_installments", 3)
    p.plan_ref = kwargs.get("plan_ref", None)
    p.original_amount = kwargs.get("original_amount", Decimal("428.83"))
    p.opened_date = kwargs.get("opened_date", date(2026, 7, 1))
    p.status = kwargs.get("status", "open")
    p.total_interest_paid = kwargs.get("total_interest_paid", Decimal("0"))
    p.total_duty_paid = kwargs.get("total_duty_paid", Decimal("0"))
    p.interest_rate = kwargs.get("interest_rate", None)
    p.created_at = kwargs.get("created_at", datetime(2026, 7, 1, 12, 0, 0))
    return p


def _service() -> InstallmentPlanService:
    service = InstallmentPlanService(session=AsyncMock())
    service._repo = AsyncMock()
    service._import_repo = AsyncMock()
    service._txn_repo = AsyncMock()
    return service


class TestCreatePlanWithRule:
    async def test_creates_plan_and_matching_rule(self):
        service = _service()
        plan = _plan()
        service._repo.create.return_value = plan

        result = await service.create_plan_with_rule(
            InstallmentPlanCreate(
                account_id=1,
                description="COMPRA IKEA",
                total_installments=3,
                opened_date=date(2026, 7, 1),
                pattern="IKEA",
                amount=None,
                mode="auto",
            )
        )

        service._repo.create.assert_awaited_once_with(
            account_id=1, description="COMPRA IKEA", total_installments=3, opened_date=date(2026, 7, 1),
            plan_ref=None, original_amount=None,
        )
        service._import_repo.create_rule.assert_awaited_once()
        rule_data = service._import_repo.create_rule.call_args[0][0]
        assert rule_data.pattern == "IKEA"
        assert rule_data.installment_plan_id == plan.id
        assert result.id == plan.id
        assert result.captured_installments == 0

    async def test_normalizes_positive_match_amount_to_negative(self):
        # Imported expense rows always carry a negative amount (see _rule_matches in
        # imports/service.py, which compares against it directly); a user typing the
        # amount off their bank statement naturally enters it positive, so the rule
        # would silently never match without this normalization.
        service = _service()
        service._repo.create.return_value = _plan()

        await service.create_plan_with_rule(
            InstallmentPlanCreate(
                account_id=1,
                description="COMPRA IKEA",
                total_installments=3,
                opened_date=date(2026, 7, 1),
                pattern="IKEA",
                amount=Decimal("142.94"),
                mode="auto",
            )
        )

        rule_data = service._import_repo.create_rule.call_args[0][0]
        assert rule_data.amount == Decimal("-142.94")


class TestEnsurePlanForRef:
    async def test_returns_existing_plan_without_creating(self):
        service = _service()
        existing = _plan(id=7, plan_ref="00024")
        service._repo.get_by_account_and_plan_ref.return_value = existing
        service._repo.get_with_captured_count.return_value = (existing, 2)

        plan, created = await service.ensure_plan_for_ref(
            account_id=1, plan_ref="00024", description="COMPRA IKEA",
            total_installments=3, original_amount=Decimal("428.83"), opened_date=date(2026, 7, 1),
        )

        assert created is False
        assert plan.id == 7
        service._repo.create.assert_not_awaited()

    async def test_creates_new_plan_when_not_found(self):
        service = _service()
        service._repo.get_by_account_and_plan_ref.return_value = None
        created_plan = _plan(id=9, plan_ref="00024")
        service._repo.create.return_value = created_plan

        plan, created = await service.ensure_plan_for_ref(
            account_id=1, plan_ref="00024", description="COMPRA IKEA",
            total_installments=3, original_amount=Decimal("428.83"), opened_date=date(2026, 7, 1),
        )

        assert created is True
        assert plan.id == 9
        service._repo.create.assert_awaited_once_with(
            account_id=1, description="COMPRA IKEA", total_installments=3,
            opened_date=date(2026, 7, 1), plan_ref="00024", original_amount=Decimal("428.83"),
        )
        rule_data = service._import_repo.create_rule.call_args[0][0]
        assert rule_data.pattern == "(00024/"

    async def test_text_plan_ref_is_used_as_the_rule_pattern(self):
        service = _service()
        service._repo.get_by_account_and_plan_ref.return_value = None
        service._repo.create.return_value = _plan(id=9, plan_ref="SAMPLE SHOP")

        await service.ensure_plan_for_ref(
            account_id=1, plan_ref="SAMPLE SHOP", description="SAMPLE SHOP",
            total_installments=3, original_amount=None, opened_date=date(2026, 7, 1),
        )

        assert service._import_repo.create_rule.call_args[0][0].pattern == "SAMPLE SHOP"


class TestGet:
    async def test_returns_read_model_with_captured_count(self):
        service = _service()
        plan = _plan()
        service._repo.get_with_captured_count.return_value = (plan, 2)

        result = await service.get(1)

        assert result.captured_installments == 2
        assert result.id == plan.id

    async def test_none_when_not_found(self):
        service = _service()
        service._repo.get_with_captured_count.return_value = None
        assert await service.get(999) is None


class TestList:
    async def test_maps_all_plans(self):
        service = _service()
        plans = [_plan(id=1), _plan(id=2)]
        service._repo.list.return_value = [(plans[0], 1), (plans[1], 0)]

        result = await service.list(account_id=1, status="open")

        service._repo.list.assert_awaited_once_with(1, "open")
        assert [r.captured_installments for r in result] == [1, 0]


class TestUpdate:
    async def test_returns_updated_plan(self):
        service = _service()
        plan = _plan(description="New")
        service._repo.update.return_value = plan
        service._repo.get_with_captured_count.return_value = (plan, 1)

        result = await service.update(1, "New", None)

        assert result.description == "New"

    async def test_none_when_not_found(self):
        service = _service()
        service._repo.update.return_value = None

        assert await service.update(999, "x", None) is None


class TestDelete:
    async def test_deletes_plan_and_its_rules(self):
        service = _service()
        service._import_repo.delete_rules_by_installment_plan.return_value = 1
        service._repo.delete.return_value = True

        assert await service.delete(1) is True
        service._import_repo.delete_rules_by_installment_plan.assert_awaited_once_with(1)
        service._txn_repo.delete_placeholder_for_plan.assert_awaited_once_with(1)
        service._repo.delete.assert_awaited_once_with(1)

    async def test_returns_false_when_plan_not_found(self):
        service = _service()
        service._import_repo.delete_rules_by_installment_plan.return_value = 0
        service._repo.delete.return_value = False

        assert await service.delete(999) is False


class TestUnlinkTransaction:
    async def test_unlinks_and_recomputes_status(self):
        from unittest.mock import MagicMock

        service = _service()
        txn = MagicMock(installment_plan_id=5)
        service._txn_repo.get.return_value = txn

        assert await service.unlink_transaction(plan_id=5, transaction_id=42) is True
        service._txn_repo.unlink_installment_plan.assert_awaited_once_with(42)
        service._repo.recompute_status.assert_awaited_once_with(5)

    async def test_returns_false_when_transaction_not_found(self):
        service = _service()
        service._txn_repo.get.return_value = None

        assert await service.unlink_transaction(plan_id=5, transaction_id=42) is False
        service._txn_repo.unlink_installment_plan.assert_not_awaited()

    async def test_returns_false_when_transaction_belongs_to_different_plan(self):
        from unittest.mock import MagicMock

        service = _service()
        txn = MagicMock(installment_plan_id=9)
        service._txn_repo.get.return_value = txn

        assert await service.unlink_transaction(plan_id=5, transaction_id=42) is False
        service._txn_repo.unlink_installment_plan.assert_not_awaited()


def _txn(txn_id: int, plan_id: int, description: str, day: datetime):
    from unittest.mock import MagicMock

    t = MagicMock()
    t.id = txn_id
    t.installment_plan_id = plan_id
    t.bank_description = description
    t.date = day
    t.amount = Decimal("-20.00")
    return t


class TestSlotsAndMissing:
    async def test_get_slots_unknown_plan_is_none(self):
        service = _service()
        service._repo.get.return_value = None
        assert await service.get_slots(99) is None

    async def test_get_slots_marks_the_gap(self):
        service = _service()
        service._repo.get.return_value = _plan(id=1, total_installments=3)
        service._repo.list_captured_transactions.return_value = [
            _txn(1, 1, "SHOP (00001/1)", datetime(2025, 1, 31)),
            _txn(3, 1, "SHOP (00001/3)", datetime(2025, 3, 31)),
        ]
        slots = await service.get_slots(1)
        assert [s.status for s in slots] == ["captured", "missing", "captured"]
        assert slots[1].expected_month == "2025-02"

    async def test_get_missing_groups_plans_by_statement_month(self):
        service = _service()
        service._repo.list.return_value = [
            (_plan(id=1, description="SHOP A", plan_ref="00001", total_installments=3), 2),
            (_plan(id=2, description="SHOP B", plan_ref="00002", total_installments=3), 2),
            (_plan(id=3, description="MANUAL", total_installments=12), 1),
        ]
        service._repo.list_captured_transactions.return_value = [
            _txn(1, 1, "SHOP A (00001/1)", datetime(2025, 1, 31)),
            _txn(2, 1, "SHOP A (00001/3)", datetime(2025, 3, 31)),
            _txn(3, 2, "SHOP B (00002/1)", datetime(2025, 1, 31)),
            _txn(4, 2, "SHOP B (00002/3)", datetime(2025, 3, 31)),
            _txn(5, 3, "Cetelem sofa", datetime(2025, 2, 10)),
        ]
        months = await service.get_missing()
        assert [m.month for m in months] == ["2025-02"]
        assert [(i.plan_id, i.position, i.status) for i in months[0].items] == [
            (1, 2, "missing"),
            (2, 2, "missing"),
        ]
        assert months[0].items[0].plan_ref == "00001"


class TestRelinkOrphans:
    async def test_links_orphans_to_plan_with_same_account_and_ref(self):
        service = _service()
        service._repo.list.return_value = [
            (_plan(id=27, account_id=5, plan_ref="00009"), 4),
            (_plan(id=28, account_id=5, plan_ref="00010"), 4),
        ]
        orphans = [
            _txn(1, None, "REVOLUT (00009/2)", datetime(2024, 8, 30)),
            _txn(2, None, "REVOLUT (00009/4)", datetime(2024, 10, 31)),
            _txn(3, None, "RYANAIR (00010/2)", datetime(2024, 8, 30)),
            _txn(4, None, "OTHER (00099/1)", datetime(2024, 8, 30)),
        ]
        for o in orphans:
            o.account_id = 5
        service._repo.list_unlinked_installment_transactions.return_value = orphans

        assert await service.relink_orphans() == 3

        service._repo.link_transactions.assert_any_await(27, [1, 2])
        service._repo.link_transactions.assert_any_await(28, [3])
        service._repo.recompute_status.assert_any_await(27)

    async def test_other_account_with_same_ref_is_not_linked(self):
        service = _service()
        service._repo.list.return_value = [(_plan(id=27, account_id=5, plan_ref="00009"), 0)]
        orphan = _txn(1, None, "X (00009/2)", datetime(2024, 8, 30))
        orphan.account_id = 6
        service._repo.list_unlinked_installment_transactions.return_value = [orphan]

        assert await service.relink_orphans() == 0
        service._repo.link_transactions.assert_not_awaited()


class TestRulePatternForTextRefs:
    async def test_merchant_ref_is_limited_to_installment_lines_by_the_suffix(self):
        service = _service()
        service._repo.get_by_account_and_plan_ref.return_value = None
        service._repo.create.return_value = _plan(id=9, plan_ref="SAMPLE SHOP")

        await service.ensure_plan_for_ref(
            account_id=1, plan_ref="SAMPLE SHOP", description="SAMPLE SHOP",
            total_installments=3, original_amount=None, opened_date=date(2026, 7, 1),
            rule_suffix=" (Parcela",
        )

        assert service._import_repo.create_rule.call_args[0][0].pattern == "SAMPLE SHOP (Parcela"
