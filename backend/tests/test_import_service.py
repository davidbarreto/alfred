import pytest
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

from app.features.core.embeddings.schemas import EmbeddingSearchResult
from app.features.finance.settings.schemas import FinanceSettingsRead
from app.features.finance.imports.schemas import (
    InvalidImportRuleError,
    ImportCommitGroupedRequest,
    ImportCommitGroupedRow,
    ImportCommitRequest,
    ImportCommitRow,
    ImportRuleFilters,
    ImportRuleUpdate,
    InstallmentPlanActionCommit,
)
from app.features.finance.tags.names import merge_tag_names
from app.features.finance.imports.service import (
    ImportService,
    InvalidGroupedImportError,
    _clean_description,
    _compute_dedup_hash,
    _format_family,
    _extract_json,
    _rule_matches,
)
from app.features.finance.imports.tables import ImportBatch, ImportRule
from app.features.finance.tags.tables import FinanceTag
from app.shared.protocols.llm import LlmResponse
from app.shared.protocols.statement import ParsedInstallmentPlanSignal, ParsedRow, ParsedStatement


def _row(**kwargs) -> ParsedRow:
    defaults = dict(
        date_posted=date(2026, 6, 1),
        date_value=date(2026, 6, 1),
        raw_description="COMPRA 8597 PINGO DOCE CIRCUNVALPOR CONTACTLESS",
        amount=Decimal("-23.17"),
        currency="EUR",
        balance_after=Decimal("471.09"),
    )
    defaults.update(kwargs)
    return ParsedRow(**defaults)


def _rule(**kwargs) -> ImportRule:
    defaults = dict(
        id=1,
        pattern="PINGO DOCE",
        amount=None,
        mode="auto",
        description="Pingo Doce",
        merchant="Pingo Doce",
        category_id=10,
        transfer_account_id=None,
        installment_plan_id=None,
        position=0,
    )
    defaults.update(kwargs)
    rule = ImportRule()
    for key, value in defaults.items():
        setattr(rule, key, value)
    return rule


class _FakeParser:
    provider = "fakebank"

    def __init__(self, statement: ParsedStatement) -> None:
        self._statement = statement

    def can_parse(self, filename: str, content: bytes) -> bool:
        return filename.endswith(".csv")

    def parse(self, content: bytes) -> ParsedStatement:
        return self._statement


def _statement(rows: list[ParsedRow], installment_plans_opened=None) -> ParsedStatement:
    return ParsedStatement(
        provider="fakebank",
        account_number="123",
        currency="EUR",
        period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30),
        closing_balance=Decimal("2539.65"),
        rows=rows,
        installment_plans_opened=installment_plans_opened or [],
    )


def _category(cat_id: int, name: str):
    cat = MagicMock()
    cat.id = cat_id
    cat.name = name
    return cat


def _account(account_id: int, name: str, currency: str):
    a = MagicMock()
    a.id = account_id
    a.name = name
    a.currency = currency
    return a


def _service(statement: ParsedStatement | None = None, llm=None, files=None) -> ImportService:
    service = ImportService(
        session=AsyncMock(),
        parsers={"fakebank": _FakeParser(statement or _statement([]))},
        embedding_service=AsyncMock(),
        exchange_rate_service=AsyncMock(),
        llm_provider=llm,
        file_storage=files,
    )
    service._repo = AsyncMock()
    service._txn_repo = AsyncMock()
    service._category_repo = AsyncMock()
    service._account_repo = AsyncMock()
    service._installment_plan_repo = AsyncMock()
    service._installment_plans = AsyncMock()
    service._trip_tags = AsyncMock()
    service._trip_tags.suggest.side_effect = lambda days: [[] for _ in days]
    service._finance_settings = AsyncMock()
    service._finance_settings.get.return_value = FinanceSettingsRead(cycle_start_day=1)
    service._repo.list_rules.return_value = []
    service._repo.add_rule = MagicMock()
    # session.add() is sync on a real AsyncSession; AsyncMock would otherwise turn it
    # into a coroutine-returning attribute that nothing awaits.
    service._session.add = MagicMock()
    service._repo.get_latest_closing_balance_batch.return_value = None
    service._repo.list_account_providers.return_value = []
    service._txn_repo.get_existing_dedup_hashes.return_value = set()
    service._txn_repo.get_existing_keys.return_value = set()
    service._txn_repo.find_near_amount.return_value = []
    service._txn_repo.find_unmatched_transaction.return_value = None
    service._txn_repo.find_open_plan_match.return_value = None
    service._category_repo.list.return_value = []
    service._account_repo.list.return_value = []
    service._account_repo.get.return_value = None
    service._installment_plan_repo.get_open_by_account_and_description.return_value = None
    service._installment_plan_repo.get_by_account_and_plan_ref.return_value = None
    service._fx.convert_to_eur.return_value = None
    service._embeddings.search.return_value = []
    return service


class TestCleanDescription:
    def test_strips_card_purchase_noise(self):
        assert (
            _clean_description("COMPRA 8597 PINGO DOCE CIRCUNVALPOR CONTACTLESS")
            == "PINGO DOCE CIRCUNVALPOR"
        )

    def test_strips_mbway_prefix(self):
        assert _clean_description("TRF MB WAY P/ ALAN GARCIA") == "ALAN GARCIA"

    def test_strips_direct_debit_prefix(self):
        assert _clean_description("DD EDP COMERCIAL  16010012887808 PT34100781").startswith(
            "EDP COMERCIAL"
        )

    def test_strips_postal_code(self):
        assert "1643-001" not in _clean_description(
            "COMPRA 8597 PAYSHOP PORTUGAL SA 1643-001 LISBOA"
        )


class TestDedupHash:
    def test_stable_for_same_row(self):
        assert _compute_dedup_hash(1, _row(), 1) == _compute_dedup_hash(1, _row(), 1)

    def test_differs_by_account(self):
        assert _compute_dedup_hash(1, _row(), 1) != _compute_dedup_hash(2, _row(), 1)

    def test_identical_rows_different_balance_get_different_hashes(self):
        row_a = _row(balance_after=Decimal("997.07"))
        row_b = _row(balance_after=Decimal("996.27"))
        assert _compute_dedup_hash(1, row_a, 1) != _compute_dedup_hash(1, row_b, 1)

    def test_occurrence_fallback_when_no_balance(self):
        row = _row(balance_after=None)
        assert _compute_dedup_hash(1, row, 1) != _compute_dedup_hash(1, row, 2)

    def test_same_day_same_amount_same_balance_disambiguated_by_posted_at(self):
        # Regression: two real top-ups on the same day, for the same amount, with an
        # Exchange in between spending each one back down to zero -- same date, same
        # description, same amount, and coincidentally the same balance_after too.
        # Without posted_at these hash identically and the second is wrongly flagged
        # as an in-file duplicate.
        morning = _row(posted_at="2025-12-05 08:01:14")
        afternoon = _row(posted_at="2025-12-05 15:57:40")
        assert _compute_dedup_hash(1, morning, 1) != _compute_dedup_hash(1, afternoon, 2)

    def test_identical_posted_at_still_collides(self):
        # A genuine repeated line (overlapping export windows) has the same timestamp
        # down to the second, so it must still be caught as a duplicate.
        row_a = _row(posted_at="2025-12-05 08:01:14")
        row_b = _row(posted_at="2025-12-05 08:01:14")
        assert _compute_dedup_hash(1, row_a, 1) == _compute_dedup_hash(1, row_b, 1)

    def test_posted_at_hour_drift_still_matches(self):
        # Regression: two real Revolut exports of the same historical period, taken
        # months apart, rendered the same transaction's Completed Date with a different
        # hour (confirmed on real files -- minute:second identical, hour off by 1).
        # A re-import must still hash to the same value as the originally-committed row.
        original_import = _row(posted_at="2024-10-14 09:46:44")
        later_reexport = _row(posted_at="2024-10-14 10:46:44")
        assert _compute_dedup_hash(1, original_import, 1) == _compute_dedup_hash(
            1, later_reexport, 1
        )

    def test_posted_at_different_minute_second_still_differs_despite_same_hour(self):
        row_a = _row(posted_at="2024-10-14 09:46:44")
        row_b = _row(posted_at="2024-10-14 09:47:44")
        assert _compute_dedup_hash(1, row_a, 1) != _compute_dedup_hash(1, row_b, 1)

    def test_missing_posted_at_does_not_crash(self):
        row_a = _row(posted_at=None)
        row_b = _row(posted_at=None)
        assert _compute_dedup_hash(1, row_a, 1) == _compute_dedup_hash(1, row_b, 1)


def _match_row(description="COMPRA 8597 PINGO DOCE", amount="-5", day=date(2026, 6, 1)):
    row = MagicMock()
    row.bank_description = description
    row.amount = Decimal(amount)
    row.transaction_date = day
    return row


def _tagged(rule: ImportRule, *names: str) -> ImportRule:
    rule.tags = [FinanceTag(name=name) for name in names]
    return rule


def _tag_rule(**kwargs) -> ImportRule:
    """A rule that only adds tags."""
    tags = kwargs.pop("tags", ["work"])
    defaults = dict(description=None, merchant=None, category_id=None)
    defaults.update(kwargs)
    return _tagged(_rule(**defaults), *tags)


class TestRuleMatches:
    def test_case_insensitive_substring(self):
        assert _rule_matches(_rule(), _match_row("compra 8597 pingo doce sao mamede"), 1) is True

    def test_no_match(self):
        assert _rule_matches(_rule(), _match_row("CONTINENTE BOM DIA"), 1) is False

    def test_amount_constrained_rule(self):
        rule = _rule(pattern="PAYSHOP", amount=Decimal("-10.00"))
        assert _rule_matches(rule, _match_row("COMPRA 8597 PAYSHOP PORTUGAL", "-10.00"), 1) is True
        assert _rule_matches(rule, _match_row("COMPRA 8597 PAYSHOP PORTUGAL", "-25.00"), 1) is False

    def test_account_condition(self):
        rule = _rule(account_id=3)
        assert _rule_matches(rule, _match_row(), 3) is True
        assert _rule_matches(rule, _match_row(), 4) is False

    def test_date_range_is_inclusive(self):
        rule = _rule(date_from=date(2026, 12, 17), date_to=date(2026, 12, 23))
        assert _rule_matches(rule, _match_row(day=date(2026, 12, 17)), 1) is True
        assert _rule_matches(rule, _match_row(day=date(2026, 12, 23)), 1) is True
        assert _rule_matches(rule, _match_row(day=date(2026, 12, 16)), 1) is False
        assert _rule_matches(rule, _match_row(day=date(2026, 12, 24)), 1) is False

    def test_open_ended_dates(self):
        assert _rule_matches(_rule(date_from=date(2026, 6, 1)), _match_row(day=date(2027, 1, 1)), 1) is True
        assert _rule_matches(_rule(date_to=date(2026, 5, 31)), _match_row(day=date(2026, 6, 1)), 1) is False

    def test_direction(self):
        expense = _rule(direction="expense")
        income = _rule(direction="income")
        assert _rule_matches(expense, _match_row(amount="-5"), 1) is True
        assert _rule_matches(expense, _match_row(amount="5"), 1) is False
        assert _rule_matches(income, _match_row(amount="5"), 1) is True
        assert _rule_matches(income, _match_row(amount="-5"), 1) is False

    def test_no_pattern_matches_every_description(self):
        rule = _rule(pattern=None, account_id=3)
        assert _rule_matches(rule, _match_row("ANYTHING AT ALL"), 3) is True


class TestRuleTags:
    @pytest.mark.asyncio
    async def test_tag_only_rule_does_not_hide_a_category_rule_below_it(self):
        service = _service(_statement([_row()]))
        service._repo.list_rules.return_value = [_tag_rule(pattern="PINGO", position=0), _rule(position=1)]
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        row = preview.rows[0]
        assert row.category_id == 10
        assert row.suggestion_source == "rule_auto"
        assert row.tag_names == ["work"]

    @pytest.mark.asyncio
    async def test_tags_from_every_matching_rule_are_added(self):
        service = _service(_statement([_row()]))
        service._repo.list_rules.return_value = [
            _tagged(_rule(position=0), "groceries"),
            _tag_rule(pattern=None, account_id=1, tags=["travel", "Groceries"]),
            _tag_rule(pattern="CONTINENTE", tags=["never"]),
        ]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].tag_names == ["groceries", "travel"]

    @pytest.mark.asyncio
    async def test_category_rule_tags_apply_with_its_category(self):
        service = _service(_statement([_row()]))
        service._repo.list_rules.return_value = [_tagged(_rule(), "home")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].category_id == 10
        assert preview.rows[0].tag_names == ["home"]
        assert preview.rows[0].needs_review is False

    @pytest.mark.asyncio
    async def test_suggest_tag_rule_flags_the_row_for_review(self):
        service = _service(_statement([_row()]))
        service._repo.list_rules.return_value = [_rule(), _tag_rule(pattern="PINGO", mode="suggest")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].tag_names == ["work"]
        assert preview.rows[0].review_reasons == ["rule_suggested"]
        assert preview.rows[0].needs_review is True
        assert preview.needs_review_count == 1

    @pytest.mark.asyncio
    async def test_account_condition_uses_the_import_account(self):
        service = _service(_statement([_row()]))
        service._repo.list_rules.return_value = [_tag_rule(pattern=None, account_id=2)]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].tag_names == []

    @pytest.mark.asyncio
    async def test_duplicate_rows_get_no_tags(self):
        service = _service(_statement([_row()]))
        service._repo.list_rules.return_value = [_tag_rule(pattern="PINGO")]
        service._txn_repo.get_existing_dedup_hashes.return_value = {
            _compute_dedup_hash(1, _row(), 1)
        }

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].status == "duplicate"
        assert preview.rows[0].tag_names == []

    @pytest.mark.asyncio
    async def test_preview_offers_trip_tags_per_row(self):
        service = _service(_statement([_row(), _row(balance_after=Decimal("5"))]))
        service._trip_tags.suggest.side_effect = lambda days: [["2026", "travel"], []]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert [r.trip_tag_names for r in preview.rows] == [["2026", "travel"], []]
        days = service._trip_tags.suggest.await_args.args[0]
        assert days[0] == (preview.rows[0].date_posted, preview.rows[0].type)

    @pytest.mark.asyncio
    async def test_grouped_preview_suggests_trip_tags_in_each_group(self):
        rows = [_row(currency="EUR"), _row(currency="PLN", balance_after=Decimal("10"))]
        service = _service(_statement(rows))
        service._account_repo.list.return_value = [_account(1, "EUR Acc", "EUR"), _account(2, "PLN Acc", "PLN")]

        await service.preview_grouped({"EUR": 1, "PLN": 2}, "x.csv", b"", provider="fakebank")

        assert service._trip_tags.suggest.await_count == 2

    @pytest.mark.asyncio
    async def test_grouped_preview_matches_each_group_against_its_own_account(self):
        rows = [_row(currency="EUR"), _row(currency="PLN", balance_after=Decimal("10"))]
        service = _service(_statement(rows))
        service._account_repo.list.return_value = [_account(1, "EUR Acc", "EUR"), _account(2, "PLN Acc", "PLN")]
        service._repo.list_rules.return_value = [_tag_rule(pattern=None, account_id=2, tags=["travel"])]

        result = await service.preview_grouped({"EUR": 1, "PLN": 2}, "x.csv", b"", provider="fakebank")

        by_currency = {g.currency: g for g in result.groups}
        assert by_currency["EUR"].rows[0].tag_names == []
        assert by_currency["PLN"].rows[0].tag_names == ["travel"]


class TestExtractJson:
    def test_plain_json(self):
        assert _extract_json('{"items": []}') == {"items": []}

    def test_fenced_json(self):
        assert _extract_json('```json\n{"items": [1]}\n```') == {"items": [1]}

    def test_garbage(self):
        assert _extract_json("no json here") is None


class TestPreview:
    @pytest.mark.asyncio
    async def test_unknown_provider_returns_none(self):
        service = _service()
        assert await service.preview(1, "x.csv", b"", provider="nope") is None

    @pytest.mark.asyncio
    async def test_marks_duplicates(self):
        rows = [_row(), _row(balance_after=Decimal("400.00"))]
        service = _service(_statement(rows))
        dup_hash = _compute_dedup_hash(1, rows[0], 1)
        service._txn_repo.get_existing_dedup_hashes.return_value = {dup_hash}

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.duplicate_count == 1
        assert preview.new_count == 1
        assert preview.rows[0].status == "duplicate"
        assert preview.rows[0].duplicate_reason == "already_imported"
        assert preview.rows[1].status == "new"

    @pytest.mark.asyncio
    async def test_marks_rows_repeated_within_the_same_file(self):
        # Overlapping export date ranges can produce the exact same source line twice
        # in one file, before either has ever been imported -- this must be caught at
        # preview time, not silently dropped at commit with no visible explanation.
        rows = [_row(), _row()]
        service = _service(_statement(rows))

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].status == "new"
        assert preview.rows[1].status == "duplicate"
        assert preview.rows[1].duplicate_reason == "repeated_in_file"
        assert preview.new_count == 1
        assert preview.duplicate_count == 1

    @pytest.mark.asyncio
    async def test_does_not_flag_coincidental_same_balance_rows_as_duplicates(self):
        # Regression for the Revolut top-up scenario: two distinct top-ups on the same
        # day, same amount, same description, whose balance coincidentally matches
        # because each was spent back down to zero by an Exchange in between. These are
        # real, separate transactions and must both come through as "new".
        rows = [
            _row(
                raw_description="Apple Pay top-up by *7098",
                amount=Decimal("200.00"),
                balance_after=Decimal("200.00"),
                posted_at="2025-12-05 08:01:14",
            ),
            _row(
                raw_description="Apple Pay top-up by *7098",
                amount=Decimal("200.00"),
                balance_after=Decimal("200.00"),
                posted_at="2025-12-05 15:57:40",
            ),
        ]
        service = _service(_statement(rows))

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].status == "new"
        assert preview.rows[1].status == "new"
        assert preview.new_count == 2
        assert preview.duplicate_count == 0

    @pytest.mark.asyncio
    async def test_card_format_row_flagged_duplicate_by_content_when_key_exists_in_db(self):
        # No balance_after (card-format statement, e.g. ActivoBank card export) --
        # the per-file occurrence counter isn't reproducible across separate import
        # runs, so cross-import matching must go by (date, description, amount)
        # content instead of hash equality.
        rows = [_row(balance_after=None, amount=Decimal("-248.46"))]
        service = _service(_statement(rows))
        service._txn_repo.get_existing_keys.return_value = {
            (date(2026, 6, 1), rows[0].raw_description, Decimal("248.46"))
        }

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].status == "duplicate"
        assert preview.rows[0].duplicate_reason == "already_imported"
        assert preview.duplicate_count == 1
        assert preview.new_count == 0

    @pytest.mark.asyncio
    async def test_same_amount_a_few_days_away_is_flagged_but_stays_new(self):
        # The same charge can arrive with another date from a different export; the
        # exact-key check misses it, so the row gets a warning (not a duplicate status).
        rows = [_row(balance_after=None, amount=Decimal("-154.40"))]
        service = _service(_statement(rows))
        service._txn_repo.find_near_amount.return_value = [
            (9, rows[0].date_posted + timedelta(days=6), "Far", Decimal("154.40")),
            (7, rows[0].date_posted + timedelta(days=2), "Decathlon", Decimal("154.40")),
            (8, rows[0].date_posted + timedelta(days=8), "Too far", Decimal("154.40")),
            (6, rows[0].date_posted, "Other amount", Decimal("10.00")),
        ]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        row = preview.rows[0]
        assert row.status == "new"
        assert row.near_duplicate.transaction_id == 7
        assert row.near_duplicate.label == "Decathlon"
        assert row.near_duplicate.date == rows[0].date_posted + timedelta(days=2)
        service._txn_repo.find_near_amount.assert_awaited_once()
        args = service._txn_repo.find_near_amount.await_args.args
        assert args[1] == {Decimal("154.40")}
        assert args[2] == rows[0].date_posted - timedelta(days=7)
        assert args[3] == rows[0].date_posted + timedelta(days=7)

    @pytest.mark.asyncio
    async def test_window_follows_the_setting(self):
        rows = [_row(balance_after=None, amount=Decimal("-154.40"))]
        service = _service(_statement(rows))
        service._finance_settings.get.return_value = FinanceSettingsRead(
            cycle_start_day=1, import_near_duplicate_days=3
        )
        service._txn_repo.find_near_amount.return_value = [
            (7, rows[0].date_posted + timedelta(days=4), "Too far now", Decimal("154.40")),
            (8, rows[0].date_posted - timedelta(days=3), "Inside", Decimal("154.40")),
        ]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].near_duplicate.transaction_id == 8
        args = service._txn_repo.find_near_amount.await_args.args
        assert args[2] == rows[0].date_posted - timedelta(days=3)
        assert args[3] == rows[0].date_posted + timedelta(days=3)

    @pytest.mark.asyncio
    async def test_no_nearby_match_leaves_row_unflagged(self):
        rows = [_row(balance_after=None, amount=Decimal("-154.40"))]
        service = _service(_statement(rows))

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].near_duplicate is None

    @pytest.mark.asyncio
    async def test_exact_duplicate_row_is_not_also_flagged_near(self):
        rows = [_row(balance_after=None, amount=Decimal("-248.46"))]
        service = _service(_statement(rows))
        service._txn_repo.get_existing_keys.return_value = {
            (date(2026, 6, 1), rows[0].raw_description, Decimal("248.46"))
        }

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].near_duplicate is None
        service._txn_repo.find_near_amount.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_card_format_genuine_same_day_repeats_both_marked_new(self):
        # Real bank statements can legitimately repeat the exact same (date,
        # description, amount) within one file (e.g. two identical stamp-duty lines
        # on the same day) -- as long as the DB has no existing match for that key,
        # both must come through as new, not be flagged as duplicates of each other.
        rows = [
            _row(balance_after=None, raw_description="IMPOSTO DO SELO", amount=Decimal("-0.02")),
            _row(balance_after=None, raw_description="IMPOSTO DO SELO", amount=Decimal("-0.02")),
        ]
        service = _service(_statement(rows))
        service._txn_repo.get_existing_keys.return_value = set()

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].status == "new"
        assert preview.rows[1].status == "new"
        assert preview.new_count == 2
        assert preview.duplicate_count == 0

    @pytest.mark.asyncio
    async def test_card_format_row_not_flagged_when_key_absent_from_db(self):
        rows = [_row(balance_after=None)]
        service = _service(_statement(rows))
        service._txn_repo.get_existing_keys.return_value = set()

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].status == "new"

    @pytest.mark.asyncio
    async def test_auto_rule_applies_category_and_description(self):
        service = _service(_statement([_row()]))
        service._repo.list_rules.return_value = [_rule()]
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        row = preview.rows[0]
        assert row.category_id == 10
        assert row.category_name == "Groceries"
        assert row.description == "Pingo Doce"
        assert row.suggestion_source == "rule_auto"
        assert row.needs_review is False
        assert row.review_reasons == []

    @pytest.mark.asyncio
    async def test_suggest_rule_flags_for_review(self):
        service = _service(_statement([_row()]))
        service._repo.list_rules.return_value = [_rule(mode="suggest")]
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].suggestion_source == "rule_suggest"
        assert preview.rows[0].needs_review is True
        assert preview.rows[0].review_reasons == ["rule_suggested"]
        assert preview.needs_review_count == 1

    @pytest.mark.asyncio
    async def test_transfer_rule_sets_type_and_counterpart(self):
        row = _row(raw_description="TRF P/ PoupeUp", amount=Decimal("-100.00"))
        service = _service(_statement([row]))
        service._repo.list_rules.return_value = [
            _rule(pattern="PoupeUp", description=None, merchant=None, category_id=None, transfer_account_id=5)
        ]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].type == "transfer"
        assert preview.rows[0].counterpart_account_id == 5
        assert preview.rows[0].needs_review is False
        assert preview.rows[0].review_reasons == []

    @pytest.mark.asyncio
    async def test_card_format_transfer_row_flagged_duplicate_by_signed_amount(self):
        # Regression: a no-balance (card-format, e.g. Nubank) row that a transfer
        # rule reclassifies is stored at commit time with its *signed* amount (see
        # commit()), not abs() like every other row -- the dedup key computed here
        # must already know the row is a transfer, or it keys off abs(amount) and
        # never matches the signed amount actually in the DB, so the same statement
        # re-imports as "new" forever.
        row = _row(balance_after=None, raw_description="TRF P/ PoupeUp", amount=Decimal("-100.00"))
        service = _service(_statement([row]))
        service._repo.list_rules.return_value = [
            _rule(pattern="PoupeUp", description=None, merchant=None, category_id=None, transfer_account_id=5)
        ]
        service._txn_repo.get_existing_keys.return_value = {
            (date(2026, 6, 1), row.raw_description, Decimal("-100.00"))
        }

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].type == "transfer"
        assert preview.rows[0].status == "duplicate"
        assert preview.rows[0].duplicate_reason == "already_imported"
        assert preview.duplicate_count == 1
        assert preview.new_count == 0

    @pytest.mark.asyncio
    async def test_parser_flagged_row_needs_review_even_when_categorized(self):
        row = _row()
        row.flag_reason = "redated_installment"
        service = _service(_statement([row]))
        service._repo.list_rules.return_value = [_rule()]
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].category_id == 10
        assert preview.rows[0].suggestion_source == "rule_auto"
        assert preview.rows[0].needs_review is True
        assert preview.rows[0].review_reasons == ["redated_installment"]

    @pytest.mark.asyncio
    async def test_installment_plan_rule_match_not_overridden_by_llm(self):
        # An installment-plan rule (see InstallmentPlanService) sets installment_plan_id
        # but has no category_id -- _apply_llm must still skip the row (it already has a
        # suggestion_source from the rule), or it silently overwrites "rule_auto" with
        # "llm" and never puts the category back, hiding that a rule matched at all.
        llm = AsyncMock()
        service = _service(_statement([_row()]), llm=llm)
        service._repo.list_rules.return_value = [
            _rule(pattern="PINGO DOCE", description=None, merchant=None, category_id=None, installment_plan_id=7)
        ]
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        row = preview.rows[0]
        assert row.installment_plan_id == 7
        assert row.suggestion_source == "rule_auto"
        llm.complete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_parser_flagged_row_combines_with_uncategorized_reason(self):
        row = _row()
        row.flag_reason = "redated_installment"
        service = _service(_statement([row]))

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].needs_review is True
        assert preview.rows[0].review_reasons == ["uncategorized", "redated_installment"]

    @pytest.mark.asyncio
    async def test_income_detected_from_positive_amount(self):
        row = _row(raw_description="TRANSFERENCIA - VENCIMENTO", amount=Decimal("3878.41"))
        service = _service(_statement([row]))

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].type == "income"

    @pytest.mark.asyncio
    async def test_knn_vote_applies_category(self):
        service = _service(_statement([_row()]))
        service._category_repo.list.return_value = [_category(10, "Groceries")]
        result = MagicMock(spec=EmbeddingSearchResult)
        result.source_id = 42
        result.similarity = 0.9
        service._embeddings.search.return_value = [result]
        neighbour = MagicMock()
        neighbour.id = 42
        neighbour.category_id = 10
        service._txn_repo.get_by_ids.return_value = [neighbour]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        row = preview.rows[0]
        assert row.category_id == 10
        assert row.suggestion_source == "knn"
        assert row.confidence == 1.0
        # Similarity-based matches are weaker evidence than an explicit rule or a
        # direct AI categorization, so they're flagged for review just like those --
        # previously they slipped through uncounted and unhighlighted in the UI.
        assert row.needs_review is True
        assert row.review_reasons == ["similarity_suggested"]

    @pytest.mark.asyncio
    async def test_knn_below_vote_threshold_leaves_uncategorized(self):
        service = _service(_statement([_row()]))
        service._category_repo.list.return_value = [
            _category(10, "Groceries"),
            _category(11, "Dining"),
        ]
        results = []
        for source_id, similarity in ((1, 0.8), (2, 0.8)):
            r = MagicMock(spec=EmbeddingSearchResult)
            r.source_id = source_id
            r.similarity = similarity
            results.append(r)
        service._embeddings.search.return_value = results
        n1, n2 = MagicMock(), MagicMock()
        n1.id, n1.category_id = 1, 10
        n2.id, n2.category_id = 2, 11
        service._txn_repo.get_by_ids.return_value = [n1, n2]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].category_id is None
        assert preview.rows[0].needs_review is True
        assert preview.rows[0].review_reasons == ["uncategorized"]

    @pytest.mark.asyncio
    async def test_llm_fallback_categorizes(self):
        llm = AsyncMock()
        llm.complete.return_value = LlmResponse(
            text='{"items": [{"index": 0, "category": "Groceries", "confidence": 0.8}]}',
            tokens_input=10,
            tokens_output=10,
        )
        service = _service(_statement([_row()]), llm=llm)
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        row = preview.rows[0]
        assert row.category_id == 10
        assert row.suggestion_source == "llm"
        assert row.confidence == 0.8
        assert row.needs_review is True
        assert row.review_reasons == ["ai_suggested"]

    @pytest.mark.asyncio
    async def test_llm_call_is_logged(self):
        llm = AsyncMock()
        llm.provider = "google"
        llm.model = "gemini-2.5-flash"
        llm.complete.return_value = LlmResponse(
            text='{"items": [{"index": 0, "category": "Groceries", "confidence": 0.8}]}',
            tokens_input=42,
            tokens_output=7,
            finish_reason="STOP",
        )
        service = _service(_statement([_row()]), llm=llm)
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        await service.preview(1, "x.csv", b"", provider="fakebank")

        service._session.add.assert_called_once()
        call = service._session.add.call_args[0][0]
        assert call.provider == "google"
        assert call.model == "gemini-2.5-flash"
        assert call.feature == "finance_import_categorization"
        assert call.tokens_input == 42
        assert call.tokens_output == 7
        assert call.finish_reason == "STOP"
        service._session.commit.assert_awaited()

    @pytest.mark.asyncio
    async def test_llm_failure_does_not_log_a_call(self):
        llm = AsyncMock()
        llm.complete.side_effect = RuntimeError("boom")
        service = _service(_statement([_row()]), llm=llm)
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        await service.preview(1, "x.csv", b"", provider="fakebank")

        service._session.add.assert_not_called()

    @pytest.mark.asyncio
    async def test_llm_unknown_category_ignored(self):
        llm = AsyncMock()
        llm.complete.return_value = LlmResponse(
            text='{"items": [{"index": 0, "category": "Made Up", "confidence": 0.9}]}',
            tokens_input=10,
            tokens_output=10,
        )
        service = _service(_statement([_row()]), llm=llm)
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].category_id is None

    @pytest.mark.asyncio
    async def test_llm_failure_degrades_gracefully(self):
        llm = AsyncMock()
        llm.complete.side_effect = RuntimeError("boom")
        service = _service(_statement([_row()]), llm=llm)
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        preview = await service.preview(1, "x.csv", b"", provider="fakebank")

        assert preview.rows[0].category_id is None
        assert preview.new_count == 1


def _commit_row(**kwargs) -> ImportCommitRow:
    defaults = dict(
        date_posted=date(2026, 6, 1),
        bank_description="COMPRA 8597 PINGO DOCE CONTACTLESS",
        amount=Decimal("-23.17"),
        type="expense",
        deduplication_hash="hash-1",
        description="Pingo Doce",
        category_id=10,
    )
    defaults.update(kwargs)
    return ImportCommitRow(**defaults)


def _commit_request(
    rows: list[ImportCommitRow], installment_plan_actions=None, tag_names=None
) -> ImportCommitRequest:
    return ImportCommitRequest(
        account_id=1,
        provider="fakebank",
        source_file="x.csv",
        currency="EUR",
        period_start=date(2026, 7, 1),
        period_end=date(2026, 7, 31),
        closing_balance=Decimal("100.00"),
        rows=rows,
        installment_plan_actions=installment_plan_actions or [],
        tag_names=tag_names or [],
    )


class TestCommit:
    def _prepare(self, service: ImportService) -> None:
        batch = ImportBatch()
        batch.id = 7
        service._repo.add_batch.return_value = batch

        created = []

        async def _add(data, amount_eur=None):
            txn = MagicMock()
            txn.id = len(created) + 100
            txn.category_id = data.category_id
            txn.type = data.type
            txn.bank_description = data.bank_description
            txn.description = data.description
            txn.amount = data.amount
            txn.amount_eur = amount_eur
            created.append(data)
            return txn

        service._txn_repo.add.side_effect = _add
        service._created = created

    @pytest.mark.asyncio
    async def test_inserts_rows_and_skips_duplicates(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = {"hash-dup"}
        rows = [_commit_row(), _commit_row(deduplication_hash="hash-dup")]

        result = await service.commit(_commit_request(rows))

        assert result.batch_id == 7
        assert result.inserted == 1
        assert result.skipped_duplicates == 1
        assert len(service._created) == 1
        assert service._created[0].import_batch_id == 7
        assert service._created[0].source == "fakebank"

    @pytest.mark.asyncio
    async def test_applies_batch_wide_tag_names_to_every_inserted_row(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = set()
        rows = [_commit_row(deduplication_hash="hash-a"), _commit_row(deduplication_hash="hash-b")]

        await service.commit(_commit_request(rows, tag_names=["Travel"]))

        assert len(service._created) == 2
        assert all(data.tags == ["Travel"] for data in service._created)

    @pytest.mark.asyncio
    async def test_row_tags_are_added_on_top_of_batch_tags(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = set()
        rows = [
            _commit_row(deduplication_hash="hash-a", tag_names=["Rome", "travel"]),
            _commit_row(deduplication_hash="hash-b"),
        ]

        await service.commit(_commit_request(rows, tag_names=["Travel"]))

        by_hash = {d.deduplication_hash: d.tags for d in service._created}
        assert by_hash["hash-a"] == ["Travel", "Rome"]
        assert by_hash["hash-b"] == ["Travel"]

    @pytest.mark.asyncio
    async def test_only_the_trip_tags_the_review_kept_are_added(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = set()
        rows = [
            _commit_row(deduplication_hash="hash-a", tag_names=["rome"], trip_tag_names=["2026", "travel", "rome"]),
            _commit_row(deduplication_hash="hash-b"),
        ]

        await service.commit(_commit_request(rows))

        by_hash = {d.deduplication_hash: d.tags for d in service._created}
        assert by_hash["hash-a"] == ["rome", "2026", "travel"]
        assert by_hash["hash-b"] == []
        service._trip_tags.suggest.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_converts_amount_to_eur_via_fx_service(self):
        service = _service()
        self._prepare(service)
        service._fx.convert_to_eur.return_value = Decimal("45.00")
        rows = [_commit_row()]

        await service.commit(_commit_request(rows))

        service._fx.convert_to_eur.assert_awaited_once()
        add_kwargs = service._txn_repo.add.call_args.kwargs
        assert add_kwargs["amount_eur"] == Decimal("45.00")

    @pytest.mark.asyncio
    async def test_duplicate_within_the_same_request_is_skipped_not_inserted_twice(self):
        # A hash repeating within request.rows (not yet in the DB) must be caught here --
        # otherwise the DB's unique constraint rejects the second insert and aborts the
        # whole batch instead of just skipping the one duplicate row.
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = set()
        rows = [
            _commit_row(deduplication_hash="hash-repeat"),
            _commit_row(deduplication_hash="hash-repeat"),
            _commit_row(deduplication_hash="hash-unique"),
        ]

        result = await service.commit(_commit_request(rows))

        assert result.inserted == 2
        assert result.skipped_duplicates == 1
        assert len(service._created) == 2

    @pytest.mark.asyncio
    async def test_syncs_account_balance_from_latest_balance_after(self):
        service = _service()
        self._prepare(service)
        rows = [
            _commit_row(deduplication_hash="h1", balance_after=Decimal("500.00")),
            _commit_row(deduplication_hash="h2", date_posted=date(2026, 6, 5), balance_after=Decimal("620.00")),
        ]

        await service.commit(_commit_request(rows))

        service._account_repo.set_balance.assert_awaited_once_with(1, Decimal("620.00"))
        service._account_repo.adjust_balance.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_syncs_account_balance_incrementally_when_no_balance_after(self):
        service = _service()
        self._prepare(service)
        rows = [
            _commit_row(deduplication_hash="h1", type="expense", amount=Decimal("-20.00")),
            _commit_row(deduplication_hash="h2", type="income", amount=Decimal("100.00")),
        ]

        await service.commit(_commit_request(rows))

        service._account_repo.adjust_balance.assert_awaited_once_with(1, Decimal("80.00"))
        service._account_repo.set_balance.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_same_day_balance_after_uses_the_last_row_of_the_statement(self):
        """Statement rows on one date are in chronological order, so the last one carries
        the account's real running balance -- not the first."""
        service = _service()
        self._prepare(service)
        rows = [
            _commit_row(deduplication_hash="h1", balance_after=Decimal("1705.63")),
            _commit_row(deduplication_hash="h2", balance_after=Decimal("1644.52")),
            _commit_row(deduplication_hash="h3", balance_after=Decimal("1599.26")),
        ]

        await service.commit(_commit_request(rows))

        service._account_repo.set_balance.assert_awaited_once_with(1, Decimal("1599.26"))

    @pytest.mark.asyncio
    async def test_incremental_sync_ignores_rows_before_opening_balance_date(self):
        """opening_balance already reflects history older than opening_balance_date, so
        importing those rows must not move the balance again."""
        service = _service()
        self._prepare(service)
        service._account_repo.get.return_value = MagicMock(opening_balance_date=date(2025, 8, 1))
        rows = [
            _commit_row(deduplication_hash="h1", date_posted=date(2025, 7, 31), type="expense", amount=Decimal("-20.00")),
            _commit_row(deduplication_hash="h2", date_posted=date(2025, 8, 1), type="expense", amount=Decimal("-5.00")),
        ]

        await service.commit(_commit_request(rows))

        service._account_repo.adjust_balance.assert_awaited_once_with(1, Decimal("-5.00"))

    @pytest.mark.asyncio
    async def test_balance_anchors_to_latest_statement_closing_balance(self):
        """Card statements report the bank's own debt; the balance is that figure plus
        whatever was posted after the statement ended, not a replay of the ledger."""
        service = _service()
        self._prepare(service)
        service._repo.get_latest_closing_balance_batch.return_value = MagicMock(
            closing_balance=Decimal("-2968.52"), period_end=date(2026, 10, 31)
        )
        service._txn_repo.sum_account_delta_from.return_value = Decimal("-40.00")
        rows = [_commit_row(deduplication_hash="h1", type="expense", amount=Decimal("-40.00"))]

        await service.commit(_commit_request(rows))

        service._txn_repo.sum_account_delta_from.assert_awaited_once_with(1, date(2026, 11, 1))
        service._account_repo.set_balance.assert_awaited_once_with(1, Decimal("-3008.52"))
        service._account_repo.adjust_balance.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_transfer_row_only_moves_its_own_account_never_the_counterpart(self):
        """counterpart_account_id is pure linking metadata (see
        TransactionService.create's note) -- an imported transfer row must never
        reach into a different account's balance from here."""
        service = _service()
        self._prepare(service)
        rows = [_commit_row(deduplication_hash="h1", type="transfer", amount=Decimal("100.00"), counterpart_account_id=9)]

        await service.commit(_commit_request(rows))

        service._account_repo.adjust_balance.assert_awaited_once_with(1, Decimal("100.00"))

    @pytest.mark.asyncio
    async def test_forced_row_bypasses_existing_hash_skip(self):
        # A row the user explicitly confirmed as genuinely new (ticked "import
        # anyway" on a preview-flagged duplicate) must be inserted even though its
        # hash matches something already in the DB.
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = {"hash-dup"}
        rows = [_commit_row(deduplication_hash="hash-dup", force=True)]

        result = await service.commit(_commit_request(rows))

        assert result.inserted == 1
        assert result.skipped_duplicates == 0
        assert len(service._created) == 1

    @pytest.mark.asyncio
    async def test_forced_row_gets_a_fresh_unique_hash(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = {"hash-dup"}
        rows = [_commit_row(deduplication_hash="hash-dup", force=True)]

        await service.commit(_commit_request(rows))

        assert service._created[0].deduplication_hash != "hash-dup"

    @pytest.mark.asyncio
    async def test_forced_row_hash_fits_the_64_char_column(self):
        service = _service()
        self._prepare(service)
        full_hash = "a" * 64
        service._txn_repo.get_existing_dedup_hashes.return_value = {full_hash}
        rows = [_commit_row(deduplication_hash=full_hash, force=True)]

        await service.commit(_commit_request(rows))

        forced = service._created[0].deduplication_hash
        assert forced != full_hash
        assert len(forced) <= 64

    @pytest.mark.asyncio
    async def test_expense_amount_stored_positive(self):
        service = _service()
        self._prepare(service)

        await service.commit(_commit_request([_commit_row(amount=Decimal("-23.17"))]))

        assert service._created[0].amount == Decimal("23.17")
        assert service._created[0].type == "expense"

    @pytest.mark.asyncio
    async def test_transfer_amount_keeps_sign(self):
        service = _service()
        self._prepare(service)
        row = _commit_row(
            type="transfer",
            amount=Decimal("-100.00"),
            category_id=None,
            counterpart_account_id=5,
        )

        await service.commit(_commit_request([row]))

        assert service._created[0].amount == Decimal("-100.00")
        assert service._created[0].counterpart_account_id == 5

    @pytest.mark.asyncio
    async def test_save_rule_creates_rule(self):
        service = _service()
        self._prepare(service)
        row = _commit_row(
            save_rule=True,
            rule_pattern="PINGO DOCE",
            rule_mode="auto",
            rule_match_amount=False,
        )

        result = await service.commit(_commit_request([row]))

        assert result.rules_created == 1
        rule = service._repo.add_rule.call_args[0][0]
        assert rule.pattern == "PINGO DOCE"
        assert rule.category_id == 10
        assert rule.amount is None

    @pytest.mark.asyncio
    async def test_categorized_transactions_are_embedded(self):
        service = _service()
        self._prepare(service)

        await service.commit(
            _commit_request([_commit_row(), _commit_row(deduplication_hash="hash-2", category_id=None)])
        )

        service._embeddings.embed_many.assert_awaited_once()
        items = service._embeddings.embed_many.call_args[0][0]
        assert len(items) == 1
        assert items[0].source_type == "transaction"
        assert "Pingo Doce" in items[0].content

    @pytest.mark.asyncio
    async def test_invokes_create_transfer_mirrors_with_created_transactions(self):
        service = _service()
        self._prepare(service)
        service._create_transfer_mirrors = AsyncMock()

        await service.commit(_commit_request([_commit_row()]))

        service._create_transfer_mirrors.assert_awaited_once()
        created = service._create_transfer_mirrors.await_args.args[0]
        assert len(created) == 1


class TestCreateTransferMirrors:
    @pytest.mark.asyncio
    async def test_creates_mirror_for_transfer_to_a_mirrored_account(self):
        service = _service()
        source = MagicMock(
            id=100, type="transfer", counterpart_account_id=9, counterpart_transaction_id=None,
            amount=Decimal("100.00"), amount_eur=Decimal("100.00"), currency="EUR",
            date="2026-06-12", description=None, bank_description="TRF POUPUP", merchant=None,
        )
        service._account_repo.get.return_value = MagicMock(auto_mirror_transfers=True, opening_balance_date=None)
        service._txn_repo.create.return_value = MagicMock(
            id=200, account_id=9, type="transfer", amount=Decimal("-100.00")
        )

        await service._create_transfer_mirrors([source])

        service._account_repo.get.assert_awaited_once_with(9)
        service._txn_repo.create.assert_awaited_once()
        mirror_data = service._txn_repo.create.await_args.args[0]
        assert mirror_data.account_id == 9
        assert mirror_data.amount == Decimal("-100.00")
        assert mirror_data.counterpart_transaction_id == 100
        assert mirror_data.counterpart_account_id is None
        assert service._txn_repo.create.await_args.kwargs["amount_eur"] == Decimal("-100.00")
        # The mirror is the counterpart account's own real transaction -- it moves
        # that account's balance by its own amount (see create()'s note).
        service._account_repo.adjust_balance.assert_awaited_once_with(9, Decimal("-100.00"))
        service._txn_repo.set_counterpart_transaction.assert_awaited_once_with(100, 200)

    async def test_skips_mirror_when_already_confirmed_linked(self):
        """A row that's already a confirmed link (real counterpart row exists --
        see commit_grouped's in-memory marking before this runs) must not also get
        a redundant mirror, or the counterpart's balance would be double-counted."""
        service = _service()
        source = MagicMock(
            id=100, type="transfer", counterpart_account_id=9, counterpart_transaction_id=555,
        )
        service._account_repo.get.return_value = MagicMock(auto_mirror_transfers=True, opening_balance_date=None)

        await service._create_transfer_mirrors([source])

        service._txn_repo.create.assert_not_awaited()
        service._account_repo.adjust_balance.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_skips_when_counterpart_flag_disabled(self):
        service = _service()
        source = MagicMock(type="transfer", counterpart_account_id=9)
        service._account_repo.get.return_value = MagicMock(auto_mirror_transfers=False, opening_balance_date=None)

        await service._create_transfer_mirrors([source])

        service._txn_repo.create.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_skips_non_transfer_rows(self):
        service = _service()
        source = MagicMock(type="expense", counterpart_account_id=None)

        await service._create_transfer_mirrors([source])

        service._account_repo.get.assert_not_awaited()
        service._txn_repo.create.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_empty_transactions_list_is_a_noop(self):
        service = _service()

        await service._create_transfer_mirrors([])

        service._account_repo.get.assert_not_awaited()
        service._txn_repo.create.assert_not_awaited()


class TestStoredFile:
    @pytest.mark.asyncio
    async def test_preview_stores_original_file(self):
        files = AsyncMock()
        service = _service(_statement([_row()]), files=files)

        preview = await service.preview(1, "mov junho.csv", b"csv-bytes", provider="fakebank")

        files.save.assert_awaited_once()
        content, relative_path = files.save.call_args[0]
        assert content == b"csv-bytes"
        assert relative_path.startswith("fakebank/")
        assert relative_path.endswith("_mov_junho.csv")
        assert preview.stored_file == relative_path

    @pytest.mark.asyncio
    async def test_preview_without_storage_leaves_stored_file_empty(self):
        service = _service(_statement([_row()]))
        preview = await service.preview(1, "mov.csv", b"x", provider="fakebank")
        assert preview.stored_file is None

    @pytest.mark.asyncio
    async def test_preview_survives_storage_failure(self):
        files = AsyncMock()
        files.save.side_effect = OSError("disk full")
        service = _service(_statement([_row()]), files=files)

        preview = await service.preview(1, "mov.csv", b"x", provider="fakebank")

        assert preview.stored_file is None
        assert preview.new_count == 1

    @pytest.mark.asyncio
    async def test_commit_persists_stored_file_on_batch(self):
        service = _service()
        TestCommit()._prepare(service)
        request = _commit_request([_commit_row()])
        request.stored_file = "fakebank/abc_mov.csv"

        await service.commit(request)

        batch = service._repo.add_batch.call_args[0][0]
        assert batch.stored_file == "fakebank/abc_mov.csv"

    @pytest.mark.asyncio
    async def test_get_batch_file_returns_content_and_name(self):
        files = AsyncMock()
        files.read.return_value = b"csv-bytes"
        service = _service(files=files)
        batch = ImportBatch()
        batch.stored_file = "fakebank/abc_mov.csv"
        batch.source_file = "mov junho.csv"
        service._repo.get_batch.return_value = batch

        result = await service.get_batch_file(7)

        assert result == (b"csv-bytes", "mov junho.csv")
        files.read.assert_awaited_once_with("fakebank/abc_mov.csv")

    @pytest.mark.asyncio
    async def test_get_batch_file_none_when_not_stored(self):
        service = _service(files=AsyncMock())
        batch = ImportBatch()
        batch.stored_file = None
        service._repo.get_batch.return_value = batch

        assert await service.get_batch_file(7) is None


class TestDeleteBatch:
    @pytest.mark.asyncio
    async def test_missing_batch_returns_false(self):
        service = _service()
        service._repo.get_batch.return_value = None
        assert await service.delete_batch(99) is False

    @pytest.mark.asyncio
    async def test_deletes_transactions_embeddings_and_batch(self):
        service = _service()
        batch = ImportBatch()
        batch.stored_file = None
        service._repo.get_batch.return_value = batch
        service._txn_repo.get_ids_by_import_batch.return_value = [1, 2]
        service._txn_repo.delete_by_ids.return_value = 2

        assert await service.delete_batch(7) is True
        assert service._embeddings.delete_by_source.await_count == 2
        service._txn_repo.delete_by_ids.assert_awaited_once_with([1, 2])
        service._repo.delete_batch.assert_awaited_once_with(7)

    @pytest.mark.asyncio
    async def test_deletes_stored_file_with_batch(self):
        files = AsyncMock()
        service = _service(files=files)
        batch = ImportBatch()
        batch.stored_file = "fakebank/abc_mov.csv"
        service._repo.get_batch.return_value = batch
        service._txn_repo.get_ids_by_import_batch.return_value = []
        service._txn_repo.delete_by_ids.return_value = 0

        assert await service.delete_batch(7) is True
        files.delete.assert_awaited_once_with("fakebank/abc_mov.csv")


class TestRulesManagement:
    @pytest.mark.asyncio
    async def test_list_rules_page_delegates_to_repo_with_filters(self):
        service = _service()
        service._repo.list_rules_page.return_value = [_rule(created_at=datetime(2026, 7, 20, 10, 0))]
        filters = ImportRuleFilters(pattern="PINGO")

        rules = await service.list_rules_page(filters)

        assert len(rules) == 1
        assert rules[0].pattern == "PINGO DOCE"
        service._repo.list_rules_page.assert_awaited_once_with(filters)

    @pytest.mark.asyncio
    async def test_update_rule_returns_updated_read_model(self):
        service = _service()
        service._repo.get_rule.return_value = _rule()
        service._repo.update_rule.return_value = _tagged(
            _rule(pattern="PINGO DOCE UPDATED", created_at=datetime(2026, 7, 20, 10, 0)), "work"
        )

        result = await service.update_rule(1, ImportRuleUpdate(pattern="PINGO DOCE UPDATED", tag_names=["Work"]))

        assert result.pattern == "PINGO DOCE UPDATED"
        assert result.tag_names == ["work"]
        update = service._repo.update_rule.call_args.args[1]
        assert update.tag_names == ["work"]

    @pytest.mark.asyncio
    async def test_update_missing_rule_returns_none(self):
        service = _service()
        service._repo.get_rule.return_value = None

        assert await service.update_rule(99, ImportRuleUpdate(pattern="X")) is None
        service._repo.update_rule.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_clearing_the_only_condition_is_refused(self):
        service = _service()
        service._repo.get_rule.return_value = _rule()

        with pytest.raises(InvalidImportRuleError):
            await service.update_rule(1, ImportRuleUpdate(pattern=""))
        service._repo.update_rule.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_update_can_drop_the_pattern_when_another_condition_stays(self):
        service = _service()
        service._repo.get_rule.return_value = _rule(account_id=3)
        service._repo.update_rule.return_value = _rule(pattern=None, account_id=3, created_at=datetime(2026, 7, 20))

        result = await service.update_rule(1, ImportRuleUpdate(pattern=""))

        assert result.pattern is None

    @pytest.mark.asyncio
    async def test_update_with_reversed_dates_against_stored_ones_is_refused(self):
        service = _service()
        service._repo.get_rule.return_value = _rule(date_from=date(2026, 12, 17))

        with pytest.raises(InvalidImportRuleError):
            await service.update_rule(1, ImportRuleUpdate(date_to=date(2026, 12, 1)))

    @pytest.mark.asyncio
    async def test_reorder_reassigns_existing_slots_to_the_new_order(self):
        service = _service()
        rule_a = _rule(id=1, position=3, created_at=datetime(2026, 7, 20, 10, 0))
        rule_b = _rule(id=2, position=9, created_at=datetime(2026, 7, 20, 10, 0))
        rule_c = _rule(id=3, position=12, created_at=datetime(2026, 7, 20, 10, 0))
        service._repo.get_rules_by_ids.return_value = [rule_a, rule_b, rule_c]

        result = await service.reorder_rules([3, 1, 2])

        # Same three position slots (3, 9, 12), now handed out in the caller's order.
        assert rule_c.position == 3
        assert rule_a.position == 9
        assert rule_b.position == 12
        assert [r.id for r in result] == [3, 1, 2]
        service._repo.commit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_reorder_ignores_ids_that_no_longer_exist(self):
        service = _service()
        rule_a = _rule(id=1, position=3, created_at=datetime(2026, 7, 20, 10, 0))
        service._repo.get_rules_by_ids.return_value = [rule_a]

        result = await service.reorder_rules([1, 999])

        assert [r.id for r in result] == [1]
        assert rule_a.position == 3

    @pytest.mark.asyncio
    async def test_reorder_empty_result_does_not_commit(self):
        service = _service()
        service._repo.get_rules_by_ids.return_value = []

        result = await service.reorder_rules([404])

        assert result == []
        service._repo.commit.assert_not_awaited()


class TestRulePositionAssignment:
    @pytest.mark.asyncio
    async def test_remembered_rules_get_sequential_positions(self):
        # Multiple "Remember this" rules saved from the same commit must not collide on
        # position -- each subsequent one should be appended after the last.
        service = _service()
        TestCommit()._prepare(service)
        service._repo.next_position.return_value = 7
        rows = [
            _commit_row(deduplication_hash="h1", save_rule=True, rule_pattern="A"),
            _commit_row(deduplication_hash="h2", save_rule=True, rule_pattern="B"),
        ]

        await service.commit(_commit_request(rows))

        added = [c.args[0] for c in service._repo.add_rule.call_args_list]
        assert [r.position for r in added] == [7, 8]

    @pytest.mark.asyncio
    async def test_grouped_remembered_rules_share_one_position_counter_across_currencies(self):
        service = _service()
        TestCommitGrouped()._prepare(service)
        service._repo.next_position.return_value = 3

        request = _grouped_commit_request(
            [
                _grouped_commit_row(currency="EUR", deduplication_hash="h1", save_rule=True, rule_pattern="A"),
                _grouped_commit_row(currency="PLN", deduplication_hash="h2", save_rule=True, rule_pattern="B"),
            ],
            account_map={"EUR": 1, "PLN": 2},
        )

        await service.commit_grouped(request)

        added = [c.args[0] for c in service._repo.add_rule.call_args_list]
        assert [r.position for r in added] == [3, 4]


class TestDetectCurrencies:
    @pytest.mark.asyncio
    async def test_unknown_provider_returns_none(self):
        service = _service()
        assert await service.detect_currencies("x.csv", b"", provider="nope") is None

    @pytest.mark.asyncio
    async def test_groups_by_currency_with_counts(self):
        rows = [
            _row(currency="EUR"), _row(currency="EUR"),
            _row(currency="PLN", balance_after=Decimal("10")),
        ]
        service = _service(_statement(rows))

        result = await service.detect_currencies("x.csv", b"", provider="fakebank")

        by_currency = {d.currency: d for d in result.currencies}
        assert by_currency["EUR"].row_count == 2
        assert by_currency["PLN"].row_count == 1

    @pytest.mark.asyncio
    async def test_auto_resolves_when_exactly_one_account_matches(self):
        service = _service(_statement([_row(currency="PLN")]))
        service._account_repo.list.return_value = [_account(5, "Revolut PLN", "PLN")]

        result = await service.detect_currencies("x.csv", b"", provider="fakebank")

        detection = result.currencies[0]
        assert detection.auto_account_id == 5
        assert [a.id for a in detection.candidate_accounts] == [5]

    @pytest.mark.asyncio
    async def test_no_auto_resolve_when_multiple_accounts_share_currency(self):
        service = _service(_statement([_row(currency="EUR")]))
        service._account_repo.list.return_value = [
            _account(1, "ActivoBank", "EUR"), _account(2, "PoupeUp", "EUR"),
        ]

        result = await service.detect_currencies("x.csv", b"", provider="fakebank")

        detection = result.currencies[0]
        assert detection.auto_account_id is None
        assert len(detection.candidate_accounts) == 2

    @pytest.mark.asyncio
    async def test_no_candidates_when_no_account_matches(self):
        service = _service(_statement([_row(currency="USD")]))
        service._account_repo.list.return_value = [_account(1, "ActivoBank", "EUR")]

        result = await service.detect_currencies("x.csv", b"", provider="fakebank")

        detection = result.currencies[0]
        assert detection.auto_account_id is None
        assert detection.candidate_accounts == []

    @pytest.mark.asyncio
    async def test_auto_resolves_by_provider_name_when_multiple_accounts_share_currency(self):
        service = _service(_statement([_row(currency="EUR")]))
        service._account_repo.list.return_value = [
            _account(1, "ActivoBank EUR", "EUR"), _account(2, "Fakebank EUR", "EUR"),
        ]

        result = await service.detect_currencies("x.csv", b"", provider="fakebank")

        detection = result.currencies[0]
        assert detection.auto_account_id == 2
        assert len(detection.candidate_accounts) == 2

    @pytest.mark.asyncio
    async def test_no_auto_resolve_when_provider_name_matches_multiple_accounts(self):
        service = _service(_statement([_row(currency="EUR")]))
        service._account_repo.list.return_value = [
            _account(1, "Fakebank EUR Main", "EUR"), _account(2, "Fakebank EUR Savings", "EUR"),
        ]

        result = await service.detect_currencies("x.csv", b"", provider="fakebank")

        detection = result.currencies[0]
        assert detection.auto_account_id is None


class TestPreviewGrouped:
    @pytest.mark.asyncio
    async def test_unknown_provider_returns_none(self):
        service = _service()
        assert await service.preview_grouped({}, "x.csv", b"", provider="nope") is None

    @pytest.mark.asyncio
    async def test_missing_account_map_entry_raises(self):
        service = _service(_statement([_row(currency="PLN")]))

        with pytest.raises(InvalidGroupedImportError):
            await service.preview_grouped({}, "x.csv", b"", provider="fakebank")

    @pytest.mark.asyncio
    async def test_groups_rows_by_currency(self):
        rows = [
            _row(currency="EUR", raw_description="A"),
            _row(currency="PLN", raw_description="B", balance_after=Decimal("10")),
        ]
        service = _service(_statement(rows))
        service._account_repo.list.return_value = [
            _account(1, "EUR Acc", "EUR"), _account(2, "PLN Acc", "PLN"),
        ]

        result = await service.preview_grouped(
            {"EUR": 1, "PLN": 2}, "x.csv", b"", provider="fakebank"
        )

        by_currency = {g.currency: g for g in result.groups}
        assert by_currency["EUR"].account_id == 1
        assert by_currency["EUR"].account_name == "EUR Acc"
        assert len(by_currency["EUR"].rows) == 1
        assert by_currency["PLN"].account_id == 2
        assert len(by_currency["PLN"].rows) == 1

    @pytest.mark.asyncio
    async def test_top_level_counts_sum_across_groups(self):
        rows = [_row(currency="EUR"), _row(currency="PLN", balance_after=Decimal("10"))]
        service = _service(_statement(rows))
        service._account_repo.list.return_value = [
            _account(1, "EUR Acc", "EUR"), _account(2, "PLN Acc", "PLN"),
        ]

        result = await service.preview_grouped(
            {"EUR": 1, "PLN": 2}, "x.csv", b"", provider="fakebank"
        )

        assert result.new_count == 2

    @pytest.mark.asyncio
    async def test_rules_applied_per_group(self):
        service = _service(_statement([_row(currency="EUR")]))
        service._account_repo.list.return_value = [_account(1, "EUR Acc", "EUR")]
        service._repo.list_rules.return_value = [_rule()]
        service._category_repo.list.return_value = [_category(10, "Groceries")]

        result = await service.preview_grouped({"EUR": 1}, "x.csv", b"", provider="fakebank")

        row = result.groups[0].rows[0]
        assert row.category_id == 10
        assert row.suggestion_source == "rule_auto"

    @pytest.mark.asyncio
    async def test_duplicate_marked_per_group(self):
        row = _row(currency="EUR")
        service = _service(_statement([row]))
        service._account_repo.list.return_value = [_account(1, "EUR Acc", "EUR")]
        dup_hash = _compute_dedup_hash(1, row, 1)
        service._txn_repo.get_existing_dedup_hashes.return_value = {dup_hash}

        result = await service.preview_grouped({"EUR": 1}, "x.csv", b"", provider="fakebank")

        assert result.groups[0].rows[0].status == "duplicate"
        assert result.duplicate_count == 1
        assert result.new_count == 0

    @pytest.mark.asyncio
    async def test_matching_transfer_pair_key_links_counterpart_accounts(self):
        rows = [
            _row(
                currency="EUR", raw_description="Currency exchange to BRL",
                amount=Decimal("-50.00"), suggested_type="transfer",
                transfer_pair_key="wise:TX1",
            ),
            _row(
                currency="BRL", raw_description="Currency exchange from EUR",
                amount=Decimal("300.00"), balance_after=Decimal("10"),
                suggested_type="transfer", transfer_pair_key="wise:TX1",
            ),
        ]
        service = _service(_statement(rows))
        service._account_repo.list.return_value = [
            _account(1, "Wise EUR", "EUR"), _account(2, "Wise BRL", "BRL"),
        ]

        result = await service.preview_grouped(
            {"EUR": 1, "BRL": 2}, "x.csv", b"", provider="fakebank"
        )

        by_currency = {g.currency: g for g in result.groups}
        assert by_currency["EUR"].rows[0].counterpart_account_id == 2
        assert by_currency["BRL"].rows[0].counterpart_account_id == 1

    @pytest.mark.asyncio
    async def test_transfer_pair_not_linked_when_legs_resolve_to_same_account(self):
        rows = [
            _row(currency="EUR", raw_description="leg A", suggested_type="transfer", transfer_pair_key="wise:TX1"),
            _row(
                currency="EUR", raw_description="leg B", suggested_type="transfer",
                transfer_pair_key="wise:TX1", balance_after=Decimal("10"),
            ),
        ]
        service = _service(_statement(rows))
        service._account_repo.list.return_value = [_account(1, "EUR Acc", "EUR")]

        result = await service.preview_grouped({"EUR": 1}, "x.csv", b"", provider="fakebank")

        assert all(row.counterpart_account_id is None for row in result.groups[0].rows)

    @pytest.mark.asyncio
    async def test_transfer_pair_does_not_override_rule_assigned_counterpart(self):
        rows = [
            _row(currency="EUR", raw_description="leg A", suggested_type="transfer", transfer_pair_key="wise:TX1"),
            _row(
                currency="BRL", raw_description="leg B", suggested_type="transfer",
                transfer_pair_key="wise:TX1", balance_after=Decimal("10"),
            ),
        ]
        service = _service(_statement(rows))
        service._account_repo.list.return_value = [
            _account(1, "Wise EUR", "EUR"), _account(2, "Wise BRL", "BRL"),
        ]
        service._repo.list_rules.return_value = [_rule(pattern="leg A", transfer_account_id=99)]

        result = await service.preview_grouped({"EUR": 1, "BRL": 2}, "x.csv", b"", provider="fakebank")

        by_currency = {g.currency: g for g in result.groups}
        assert by_currency["EUR"].rows[0].counterpart_account_id == 99
        assert by_currency["BRL"].rows[0].counterpart_account_id is None


def _grouped_commit_row(**kwargs) -> ImportCommitGroupedRow:
    defaults = dict(
        date_posted=date(2026, 6, 1),
        bank_description="Some desc",
        amount=Decimal("-10.00"),
        type="expense",
        currency="EUR",
        deduplication_hash="hash-1",
        category_id=10,
    )
    defaults.update(kwargs)
    return ImportCommitGroupedRow(**defaults)


def _grouped_commit_request(rows, account_map=None) -> ImportCommitGroupedRequest:
    return ImportCommitGroupedRequest(
        provider="fakebank",
        source_file="x.csv",
        account_map=account_map if account_map is not None else {"EUR": 1},
        rows=rows,
    )


class TestCommitGrouped:
    def _prepare(self, service: ImportService):
        batches: list = []

        async def _add_batch(batch):
            batch.id = len(batches) + 1
            batches.append(batch)
            return batch
        service._repo.add_batch.side_effect = _add_batch

        created: list = []

        async def _add_txn(data, amount_eur=None):
            txn = MagicMock()
            txn.id = len(created) + 100
            txn.category_id = data.category_id
            txn.type = data.type
            txn.bank_description = data.bank_description
            txn.description = data.description
            txn.amount_eur = amount_eur
            txn.account_id = data.account_id
            txn.counterpart_account_id = data.counterpart_account_id
            txn.deduplication_hash = data.deduplication_hash
            created.append(data)
            return txn
        service._txn_repo.add.side_effect = _add_txn
        service._repo.add_rule = MagicMock()
        service._account_repo.get.return_value = MagicMock(auto_mirror_transfers=False, opening_balance_date=None)
        return created, batches

    @pytest.mark.asyncio
    async def test_missing_account_map_entry_raises(self):
        service = _service()
        request = _grouped_commit_request([_grouped_commit_row()], account_map={})

        with pytest.raises(InvalidGroupedImportError):
            await service.commit_grouped(request)

    @pytest.mark.asyncio
    async def test_missing_account_raises(self):
        service = _service()
        service._account_repo.get.return_value = None
        request = _grouped_commit_request([_grouped_commit_row()], account_map={"EUR": 999})

        with pytest.raises(InvalidGroupedImportError):
            await service.commit_grouped(request)

    @pytest.mark.asyncio
    async def test_row_tags_are_added_on_top_of_batch_tags(self):
        service = _service()
        created, _ = self._prepare(service)
        request = _grouped_commit_request(
            [
                _grouped_commit_row(deduplication_hash="h1", tag_names=["Rome"]),
                _grouped_commit_row(deduplication_hash="h2"),
            ]
        )
        request.tag_names = ["Travel"]

        await service.commit_grouped(request)

        by_hash = {d.deduplication_hash: d.tags for d in created}
        assert by_hash["h1"] == ["Travel", "Rome"]
        assert by_hash["h2"] == ["Travel"]

    @pytest.mark.asyncio
    async def test_creates_one_batch_per_currency(self):
        service = _service()
        created, batches = self._prepare(service)

        request = _grouped_commit_request(
            [
                _grouped_commit_row(currency="EUR", deduplication_hash="h1"),
                _grouped_commit_row(currency="PLN", deduplication_hash="h2"),
            ],
            account_map={"EUR": 1, "PLN": 2},
        )

        result = await service.commit_grouped(request)

        assert len(batches) == 2
        assert len(result.batches) == 2
        assert result.total_inserted == 2
        currencies = {b.currency: b for b in result.batches}
        assert currencies["EUR"].account_id == 1
        assert currencies["PLN"].account_id == 2

    @pytest.mark.asyncio
    async def test_skips_duplicates_per_row(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = {"h1"}

        request = _grouped_commit_request(
            [
                _grouped_commit_row(currency="EUR", deduplication_hash="h1"),
                _grouped_commit_row(currency="EUR", deduplication_hash="h2"),
            ],
            account_map={"EUR": 1},
        )

        result = await service.commit_grouped(request)

        assert result.total_inserted == 1
        assert result.total_skipped_duplicates == 1

    @pytest.mark.asyncio
    async def test_converts_amount_to_eur_per_row_currency(self):
        service = _service()
        self._prepare(service)
        service._fx.convert_to_eur.return_value = Decimal("30.00")

        request = _grouped_commit_request(
            [_grouped_commit_row(currency="PLN", deduplication_hash="h1")],
            account_map={"PLN": 2},
        )

        await service.commit_grouped(request)

        service._fx.convert_to_eur.assert_awaited_once()
        add_kwargs = service._txn_repo.add.call_args.kwargs
        assert add_kwargs["amount_eur"] == Decimal("30.00")

    @pytest.mark.asyncio
    async def test_duplicate_within_the_same_request_is_skipped_not_inserted_twice(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = set()

        request = _grouped_commit_request(
            [
                _grouped_commit_row(currency="EUR", deduplication_hash="hash-repeat"),
                _grouped_commit_row(currency="EUR", deduplication_hash="hash-repeat"),
            ],
            account_map={"EUR": 1},
        )

        result = await service.commit_grouped(request)

        assert result.total_inserted == 1
        assert result.total_skipped_duplicates == 1

    @pytest.mark.asyncio
    async def test_transfer_amount_keeps_sign(self):
        service = _service()
        created, _ = self._prepare(service)

        request = _grouped_commit_request(
            [_grouped_commit_row(currency="EUR", type="transfer", amount=Decimal("-100.00"), category_id=None)],
            account_map={"EUR": 1},
        )

        await service.commit_grouped(request)

        assert created[0].amount == Decimal("-100.00")

    @pytest.mark.asyncio
    async def test_expense_amount_stored_positive(self):
        service = _service()
        created, _ = self._prepare(service)

        request = _grouped_commit_request(
            [_grouped_commit_row(currency="EUR", type="expense", amount=Decimal("-23.17"))],
            account_map={"EUR": 1},
        )

        await service.commit_grouped(request)

        assert created[0].amount == Decimal("23.17")

    @pytest.mark.asyncio
    async def test_save_rule_creates_rule(self):
        service = _service()
        self._prepare(service)

        request = _grouped_commit_request(
            [_grouped_commit_row(currency="EUR", save_rule=True, rule_pattern="PINGO DOCE")],
            account_map={"EUR": 1},
        )

        result = await service.commit_grouped(request)

        assert result.rules_created == 1

    @pytest.mark.asyncio
    async def test_categorized_transactions_are_embedded(self):
        service = _service()
        self._prepare(service)

        request = _grouped_commit_request(
            [_grouped_commit_row(currency="EUR", category_id=10)], account_map={"EUR": 1}
        )

        await service.commit_grouped(request)

        service._embeddings.embed_many.assert_awaited_once()
        assert len(service._embeddings.embed_many.call_args[0][0]) == 1

    @pytest.mark.asyncio
    async def test_syncs_balance_per_account_across_currency_groups(self):
        service = _service()
        self._prepare(service)
        request = _grouped_commit_request(
            [
                _grouped_commit_row(currency="EUR", deduplication_hash="h1", balance_after=Decimal("300.00")),
                _grouped_commit_row(currency="PLN", deduplication_hash="h2", type="income", amount=Decimal("50.00")),
            ],
            account_map={"EUR": 1, "PLN": 2},
        )

        await service.commit_grouped(request)

        service._account_repo.set_balance.assert_awaited_once_with(1, Decimal("300.00"))
        service._account_repo.adjust_balance.assert_awaited_once_with(2, Decimal("50.00"))

    @pytest.mark.asyncio
    async def test_confirms_currency_exchange_pair_once_both_legs_are_inserted(self):
        """Both legs of a same-event currency exchange (see _link_transfer_pairs)
        share a transfer_pair_key -- once both are actually inserted, the pairing
        should be confirmed via counterpart_transaction_id, not left as an
        unconfirmed counterpart_account_id guess."""
        service = _service()
        self._prepare(service)
        request = _grouped_commit_request(
            [
                _grouped_commit_row(
                    currency="EUR", deduplication_hash="h1", type="transfer",
                    amount=Decimal("-100.00"), category_id=None,
                    counterpart_account_id=2, transfer_pair_key="pair-1",
                ),
                _grouped_commit_row(
                    currency="PLN", deduplication_hash="h2", type="transfer",
                    amount=Decimal("434.09"), category_id=None,
                    counterpart_account_id=1, transfer_pair_key="pair-1",
                ),
            ],
            account_map={"EUR": 1, "PLN": 2},
        )

        await service.commit_grouped(request)

        service._txn_repo.set_counterpart_transaction.assert_any_await(100, 101)
        service._txn_repo.set_counterpart_transaction.assert_any_await(101, 100)

    @pytest.mark.asyncio
    async def test_confirmed_pair_does_not_double_credit_either_account(self):
        """Regression test: both legs of a same-event currency exchange are real,
        independently-inserted transactions, each already contributing its own
        correct delta via _sync_account_balance's own-leg step. The counterpart-
        credit loop must skip rows resolved into a confirmed pair here, or the
        transfer gets applied to each account twice.
        """
        service = _service()
        self._prepare(service)
        request = _grouped_commit_request(
            [
                _grouped_commit_row(
                    currency="EUR", deduplication_hash="h1", type="transfer",
                    amount=Decimal("-100.00"), category_id=None,
                    counterpart_account_id=2, transfer_pair_key="pair-1",
                ),
                _grouped_commit_row(
                    currency="PLN", deduplication_hash="h2", type="transfer",
                    amount=Decimal("434.09"), category_id=None,
                    counterpart_account_id=1, transfer_pair_key="pair-1",
                ),
            ],
            account_map={"EUR": 1, "PLN": 2},
        )

        await service.commit_grouped(request)

        calls = [c.args for c in service._account_repo.adjust_balance.await_args_list]
        assert (2, Decimal("-100.00")) not in calls  # phantom counterpart credit for the EUR leg
        assert (1, Decimal("434.09")) not in calls  # phantom counterpart credit for the PLN leg
        assert calls == [(1, Decimal("-100.00")), (2, Decimal("434.09"))]

    @pytest.mark.asyncio
    async def test_does_not_confirm_when_one_leg_of_the_pair_was_skipped(self):
        """If one leg was a duplicate and got skipped, only one transaction from the
        pair key is actually inserted -- nothing to confirm against."""
        service = _service()
        self._prepare(service)
        service._txn_repo.get_existing_dedup_hashes.return_value = {"h2"}
        request = _grouped_commit_request(
            [
                _grouped_commit_row(
                    currency="EUR", deduplication_hash="h1", type="transfer",
                    amount=Decimal("-100.00"), category_id=None,
                    counterpart_account_id=2, transfer_pair_key="pair-1",
                ),
                _grouped_commit_row(
                    currency="PLN", deduplication_hash="h2", type="transfer",
                    amount=Decimal("434.09"), category_id=None,
                    counterpart_account_id=1, transfer_pair_key="pair-1",
                ),
            ],
            account_map={"EUR": 1, "PLN": 2},
        )

        await service.commit_grouped(request)

        service._txn_repo.set_counterpart_transaction.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_does_not_confirm_when_counterpart_accounts_no_longer_match(self):
        """A row edited before commit so its counterpart_account_id no longer points
        back at the other leg's account -- the pairing is no longer trustworthy, so
        it's left unconfirmed rather than guessed at."""
        service = _service()
        self._prepare(service)
        request = _grouped_commit_request(
            [
                _grouped_commit_row(
                    currency="EUR", deduplication_hash="h1", type="transfer",
                    amount=Decimal("-100.00"), category_id=None,
                    counterpart_account_id=9, transfer_pair_key="pair-1",
                ),
                _grouped_commit_row(
                    currency="PLN", deduplication_hash="h2", type="transfer",
                    amount=Decimal("434.09"), category_id=None,
                    counterpart_account_id=1, transfer_pair_key="pair-1",
                ),
            ],
            account_map={"EUR": 1, "PLN": 2},
        )

        await service.commit_grouped(request)

        service._txn_repo.set_counterpart_transaction.assert_not_awaited()


def _plan_signal(**kwargs) -> ParsedInstallmentPlanSignal:
    defaults = dict(
        plan_ref="00024",
        description="COMPRA 4681 Cars on Booking Amsterdam",
        original_amount=Decimal("248.46"),
        total_installments=3,
        first_installment_date=date(2026, 7, 31),
    )
    defaults.update(kwargs)
    return ParsedInstallmentPlanSignal(**defaults)


class TestBuildInstallmentPlanActions:
    """Preview-time (read-only) surfacing of what committing would do for each
    plan_ref in the PDF's own schedule table."""

    @pytest.mark.asyncio
    async def test_new_plan_looks_up_unmatched_transaction_by_description_and_amount(self):
        signal = _plan_signal()
        service = _service(_statement([], installment_plans_opened=[signal]))
        service._installment_plan_repo.get_by_account_and_plan_ref.return_value = None

        result = await service.preview(1, "x.csv", b"data")

        service._txn_repo.find_unmatched_transaction.assert_awaited_once_with(
            1, "COMPRA 4681 Cars on Booking Amsterdam", Decimal("248.46"),
            date_from=date(2026, 5, 17), date_to=date(2026, 7, 31), exclude_ids=set(),
        )
        action = result.installment_plan_actions[0]
        assert action.plan_ref == "00024"
        assert action.total_installments == 3
        assert action.original_amount == Decimal("248.46")
        assert action.already_tracked is False

    @pytest.mark.asyncio
    async def test_already_tracked_plan_skips_the_match_lookup(self):
        # Matching/placeholder handling only ever happens once, right when a plan is
        # first created -- an already-tracked plan_ref needs no further DB lookup here.
        signal = _plan_signal()
        service = _service(_statement([], installment_plans_opened=[signal]))
        service._installment_plan_repo.get_by_account_and_plan_ref.return_value = MagicMock()

        result = await service.preview(1, "x.csv", b"data")

        service._txn_repo.find_unmatched_transaction.assert_not_awaited()
        assert result.installment_plan_actions[0].already_tracked is True

    @pytest.mark.asyncio
    async def test_matched_transaction_surfaced_in_action(self):
        signal = _plan_signal()
        matched = MagicMock(id=22, amount=Decimal("248.46"), bank_description="COMPRA 4681 Cars on Booking Amsterdam")
        matched.date.date.return_value = date(2026, 7, 3)
        service = _service(_statement([], installment_plans_opened=[signal]))
        service._installment_plan_repo.get_by_account_and_plan_ref.return_value = None
        service._txn_repo.find_unmatched_transaction.return_value = matched

        result = await service.preview(1, "x.csv", b"data")

        assert result.installment_plan_actions[0].matched_transaction_id == 22

    @pytest.mark.asyncio
    async def test_one_transaction_is_not_offered_to_two_plans(self):
        signals = [_plan_signal(plan_ref="00001"), _plan_signal(plan_ref="00002")]
        matched = MagicMock(id=22, amount=Decimal("248.46"), bank_description="COMPRA 4681 Cars on Booking Amsterdam")
        matched.date.date.return_value = date(2026, 7, 3)
        service = _service(_statement([], installment_plans_opened=signals))
        service._installment_plan_repo.get_by_account_and_plan_ref.return_value = None
        service._txn_repo.find_unmatched_transaction.side_effect = [matched, None]

        await service.preview(1, "x.csv", b"data")

        assert service._txn_repo.find_unmatched_transaction.await_args_list[1].kwargs["exclude_ids"] == {22}

    @pytest.mark.asyncio
    async def test_no_lookup_when_signal_has_no_original_amount(self):
        # A provider without a bank-issued plan reference or a separate lump-sum
        # purchase (e.g. Nubank's "Parcela M/N") reports original_amount=None -- there
        # is nothing to look an unmatched transaction up by, and no placeholder should
        # ever be implied for it (see TestApplyInstallmentPlanActions).
        signal = _plan_signal(plan_ref="Tap Web Vip", original_amount=None)
        service = _service(_statement([], installment_plans_opened=[signal]))
        service._installment_plan_repo.get_by_account_and_plan_ref.return_value = None

        result = await service.preview(1, "x.csv", b"data")

        service._txn_repo.find_unmatched_transaction.assert_not_awaited()
        action = result.installment_plan_actions[0]
        assert action.original_amount is None
        assert action.matched_transaction_id is None


class TestApplyInstallmentPlanRowMatches:
    """The generic, provider-agnostic check: does a plain new row match an already-
    open plan's original lump sum? This is what makes matching independent of import
    order -- a CSV row can be flagged this way whether the PDF that created the plan
    ran before or after it."""

    @pytest.mark.asyncio
    async def test_new_row_matching_open_plan_is_flagged(self):
        rows = [_row(raw_description="COMPRA 4681 Cars on Booking Amsterdam", amount=Decimal("-248.46"))]
        service = _service(_statement(rows))
        matched_plan = MagicMock(id=55)
        service._txn_repo.find_open_plan_match.return_value = matched_plan

        result = await service.preview(1, "x.csv", b"data")

        service._txn_repo.find_open_plan_match.assert_awaited_once_with(
            1, "COMPRA 4681 Cars on Booking Amsterdam", Decimal("248.46"), date(2026, 6, 1), exclude_ids=set(),
        )
        assert result.rows[0].supersedes_installment_plan_id == 55

    @pytest.mark.asyncio
    async def test_no_matching_plan_leaves_field_unset(self):
        rows = [_row(raw_description="COMPRA CONTINENTE", amount=Decimal("-50.00"))]
        service = _service(_statement(rows))
        service._txn_repo.find_open_plan_match.return_value = None

        result = await service.preview(1, "x.csv", b"data")

        assert result.rows[0].supersedes_installment_plan_id is None

    @pytest.mark.asyncio
    async def test_one_plan_is_not_claimed_by_two_rows(self):
        rows = [_row(raw_description="COMPRA A", balance_after=None), _row(raw_description="COMPRA B", balance_after=None)]
        service = _service(_statement(rows))
        service._txn_repo.find_open_plan_match.side_effect = [MagicMock(id=55), None]

        await service.preview(1, "x.csv", b"data")

        assert service._txn_repo.find_open_plan_match.await_args_list[1].kwargs["exclude_ids"] == {55}

    @pytest.mark.asyncio
    async def test_money_coming_in_is_not_checked(self):
        rows = [_row(amount=Decimal("248.46"), suggested_type="transfer")]
        service = _service(_statement(rows))

        await service.preview(1, "x.csv", b"data")

        service._txn_repo.find_open_plan_match.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_duplicate_rows_are_not_checked(self):
        rows = [_row()]
        service = _service(_statement(rows))
        service._txn_repo.get_existing_dedup_hashes.return_value = {
            _compute_dedup_hash(1, rows[0], 1)
        }

        await service.preview(1, "x.csv", b"data")

        service._txn_repo.find_open_plan_match.assert_not_awaited()


class TestApplyRulesInstallmentPlan:
    """A rule carrying installment_plan_id tags matching rows the same way category_id
    already does -- this is the generic mechanism a manually-created Cetelem/Nubank plan
    (or an ActivoBank-auto-created one) relies on to link future transactions."""

    @pytest.mark.asyncio
    async def test_matching_rule_tags_row_with_installment_plan_id(self):
        rows = [_row(raw_description="COMPRA CETELEM PARC 3/12", amount=Decimal("-50.00"))]
        service = _service(_statement(rows))
        service._repo.list_rules.return_value = [
            _rule(pattern="CETELEM", installment_plan_id=42, category_id=None, transfer_account_id=None)
        ]

        result = await service.preview(1, "x.csv", b"data")

        assert result.rows[0].installment_plan_id == 42

    @pytest.mark.asyncio
    async def test_non_matching_rule_leaves_installment_plan_id_unset(self):
        rows = [_row(raw_description="COMPRA CONTINENTE", amount=Decimal("-50.00"))]
        service = _service(_statement(rows))
        service._repo.list_rules.return_value = [
            _rule(pattern="CETELEM", installment_plan_id=42, category_id=None, transfer_account_id=None)
        ]

        result = await service.preview(1, "x.csv", b"data")

        assert result.rows[0].installment_plan_id is None


class TestApplyRulesPlanRuleShadowedByGenericRule:
    """Rules are first-match-wins, but a plan rule must still link the row when a
    generic category rule earlier in the list also matches it -- otherwise installments
    of a merchant with its own category rule (e.g. RYANAIR) never join their plan."""

    @pytest.mark.asyncio
    async def test_plan_link_applied_when_generic_rule_matches_first(self):
        rows = [_row(raw_description="COMPRA 4681 RYANAIR ABC (00010/2)", amount=Decimal("-18.21"))]
        service = _service(_statement(rows))
        service._repo.list_rules.return_value = [
            _rule(pattern="RYANAIR", category_id=9, installment_plan_id=None, transfer_account_id=None),
            _rule(pattern="00010", installment_plan_id=28, category_id=None, transfer_account_id=None),
        ]

        result = await service.preview(1, "x.csv", b"data")

        assert result.rows[0].installment_plan_id == 28
        assert result.rows[0].category_id == 9

    @pytest.mark.asyncio
    async def test_plan_link_not_applied_when_no_plan_rule_matches(self):
        rows = [_row(raw_description="COMPRA 4681 RYANAIR ABC (00011/2)", amount=Decimal("-18.21"))]
        service = _service(_statement(rows))
        service._repo.list_rules.return_value = [
            _rule(pattern="RYANAIR", category_id=9, installment_plan_id=None, transfer_account_id=None),
            _rule(pattern="00010", installment_plan_id=28, category_id=None, transfer_account_id=None),
        ]

        result = await service.preview(1, "x.csv", b"data")

        assert result.rows[0].installment_plan_id is None


def _plan_action(**kwargs) -> InstallmentPlanActionCommit:
    defaults = dict(
        plan_ref="00024",
        description="COMPRA 4681 Cars on Booking Amsterdam",
        total_installments=3,
        original_amount=Decimal("248.46"),
        already_tracked=False,
        matched_transaction_id=None,
    )
    defaults.update(kwargs)
    return InstallmentPlanActionCommit(**defaults)


class TestApplyInstallmentPlanActions:
    def _prepare(self, service: ImportService, created: bool = True) -> MagicMock:
        batch = ImportBatch()
        batch.id = 7
        service._repo.add_batch.return_value = batch
        service._txn_repo.add.side_effect = lambda data, amount_eur=None: MagicMock(
            id=100, category_id=data.category_id, type=data.type,
            bank_description=data.bank_description, amount=data.amount, amount_eur=amount_eur,
        )
        plan = MagicMock()
        plan.id = 55
        service._installment_plans.ensure_plan_for_ref.return_value = (plan, created)
        return plan

    @pytest.mark.asyncio
    async def test_creates_plan_and_supersedes_matched_transaction(self):
        service = _service()
        self._prepare(service)
        original = MagicMock(id=200, amount=Decimal("-248.46"), currency="EUR", note=None, installment_plan_id=None)
        service._txn_repo.get.return_value = original
        action = _plan_action(matched_transaction_id=200)

        await service.commit(_commit_request([], installment_plan_actions=[action]))

        service._installment_plans.ensure_plan_for_ref.assert_awaited_once_with(
            account_id=1, plan_ref="00024", description="COMPRA 4681 Cars on Booking Amsterdam",
            total_installments=3, original_amount=Decimal("248.46"), opened_date=date(2026, 7, 1), rule_suffix=None,
        )
        assert original.amount == Decimal("0.00")
        assert "Original amount -248.46" in original.note
        assert original.installment_plan_id == 55

    @pytest.mark.asyncio
    async def test_superseded_transaction_zeroes_its_eur_value_and_keeps_its_note(self):
        service = _service()
        self._prepare(service)
        original = MagicMock(
            id=200, amount=Decimal("248.46"), amount_eur=Decimal("248.46"), currency="EUR",
            note="Winter clothes", installment_plan_id=None,
        )
        service._txn_repo.get.return_value = original

        await service.commit(_commit_request([], installment_plan_actions=[_plan_action(matched_transaction_id=200)]))

        assert original.amount_eur == Decimal("0.00")
        assert original.note.startswith("Original amount 248.46")
        assert original.note.endswith("Winter clothes")

    @pytest.mark.asyncio
    async def test_no_match_creates_placeholder(self):
        service = _service()
        self._prepare(service)
        action = _plan_action(matched_transaction_id=None)

        await service.commit(_commit_request([], installment_plan_actions=[action]))

        service._txn_repo.get.assert_not_awaited()
        service._txn_repo.create_placeholder_for_plan.assert_awaited_once()
        call_kwargs = service._txn_repo.create_placeholder_for_plan.call_args.kwargs
        assert call_kwargs["account_id"] == 1
        assert call_kwargs["plan_id"] == 55
        assert call_kwargs["description"] == "COMPRA 4681 Cars on Booking Amsterdam"
        assert call_kwargs["txn_date"] == date(2026, 7, 1)
        assert "Placeholder" in call_kwargs["note"]

    @pytest.mark.asyncio
    async def test_no_original_amount_skips_placeholder_creation(self):
        # Nubank-style signal: no separate lump-sum purchase ever existed, so there's
        # nothing to anchor with a placeholder -- the plan's own rows link up via the
        # rule created in ensure_plan_for_ref instead (see _relink_new_plan_rows).
        service = _service()
        self._prepare(service)
        action = _plan_action(matched_transaction_id=None, original_amount=None)

        await service.commit(_commit_request([], installment_plan_actions=[action]))

        service._txn_repo.get.assert_not_awaited()
        service._txn_repo.create_placeholder_for_plan.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_already_tracked_action_is_a_no_op(self):
        service = _service()
        self._prepare(service)
        action = _plan_action(already_tracked=True, matched_transaction_id=200)

        await service.commit(_commit_request([], installment_plan_actions=[action]))

        service._installment_plans.ensure_plan_for_ref.assert_not_awaited()
        service._txn_repo.get.assert_not_awaited()
        service._txn_repo.create_placeholder_for_plan.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_race_where_plan_already_existed_skips_further_action(self):
        # ensure_plan_for_ref reports created=False (another request created this
        # plan_ref between preview and commit) -- nothing left to do.
        service = _service()
        self._prepare(service, created=False)
        action = _plan_action(matched_transaction_id=200)

        await service.commit(_commit_request([], installment_plan_actions=[action]))

        service._txn_repo.get.assert_not_awaited()
        service._txn_repo.create_placeholder_for_plan.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_already_zeroed_transaction_is_not_matched_again(self):
        service = _service()
        self._prepare(service)
        already_matched = MagicMock(id=200, amount=Decimal("0.00"), installment_plan_id=99)
        service._txn_repo.get.return_value = already_matched
        action = _plan_action(matched_transaction_id=200)

        await service.commit(_commit_request([], installment_plan_actions=[action]))

        assert already_matched.installment_plan_id == 99  # untouched

    @pytest.mark.asyncio
    async def test_one_failing_action_does_not_abort_the_rest_of_the_commit(self):
        # Regression for a real incident: a DB-level collision on one plan (e.g. two
        # distinct plan_refs sharing a description, before migration 058) must not
        # silently discard every other plan action AND the whole row-insert loop that
        # follows it in the same commit.
        service = _service()
        self._prepare(service)
        plan_b = MagicMock()
        plan_b.id = 66
        service._installment_plans.ensure_plan_for_ref.side_effect = [
            RuntimeError("simulated DB collision"),
            (plan_b, True),
        ]
        action_a = _plan_action(plan_ref="00018", matched_transaction_id=None)
        action_b = _plan_action(plan_ref="00019", matched_transaction_id=None)
        rows = [_commit_row(deduplication_hash="h1")]

        await service.commit(_commit_request(rows, installment_plan_actions=[action_a, action_b]))

        service._session.rollback.assert_awaited_once()
        # The second action still ran despite the first one raising.
        service._txn_repo.create_placeholder_for_plan.assert_awaited_once()
        assert service._txn_repo.create_placeholder_for_plan.call_args.kwargs["plan_id"] == 66
        # The row-insert loop that follows still ran too.
        service._txn_repo.add.assert_called_once()


class TestRelinkNewPlanRows:
    """Regression for a real incident: a plan's own first captured installment,
    when it arrives in the SAME import that opens the plan, was never tagged with
    installment_plan_id -- the plan's auto-created rule didn't exist yet when
    _apply_rules ran during preview (rule creation only happens at commit)."""

    def _prepare(self, service: ImportService) -> None:
        batch = ImportBatch()
        batch.id = 7
        service._repo.add_batch.return_value = batch
        service._txn_repo.add.side_effect = lambda data, amount_eur=None: MagicMock(
            id=100, category_id=data.category_id, type=data.type,
            bank_description=data.bank_description, amount=data.amount, amount_eur=amount_eur,
        )
        plan = MagicMock()
        plan.id = 55
        service._installment_plans.ensure_plan_for_ref.return_value = (plan, True)

    @pytest.mark.asyncio
    async def test_capital_row_gets_linked_to_plan_created_in_same_commit(self):
        service = self._service_with_rule()
        rows = [
            _commit_row(
                bank_description="COMPRA 4681 CAMAROTE TICKETS TALLIN (00021/2)",
                amount=Decimal("-12.67"),
                deduplication_hash="h1",
                installment_plan_id=None,
            )
        ]
        action = _plan_action(plan_ref="00021", matched_transaction_id=None)

        await service.commit(_commit_request(rows, installment_plan_actions=[action]))

        created_data = service._txn_repo.add.call_args.args[0]
        assert created_data.installment_plan_id == 55

    @pytest.mark.asyncio
    async def test_does_not_override_a_row_already_linked_at_preview(self):
        service = self._service_with_rule()
        rows = [
            _commit_row(
                bank_description="COMPRA 4681 CAMAROTE TICKETS TALLIN (00021/2)",
                amount=Decimal("-12.67"),
                deduplication_hash="h1",
                installment_plan_id=99,
            )
        ]
        action = _plan_action(plan_ref="00021", matched_transaction_id=None)

        await service.commit(_commit_request(rows, installment_plan_actions=[action]))

        created_data = service._txn_repo.add.call_args.args[0]
        assert created_data.installment_plan_id == 99

    @pytest.mark.asyncio
    async def test_no_op_when_no_plan_actions_in_this_commit(self):
        service = _service()
        self._prepare(service)
        rows = [_commit_row(deduplication_hash="h1")]

        await service.commit(_commit_request(rows))

        service._repo.list_rules.assert_not_awaited()

    def _service_with_rule(self) -> ImportService:
        service = _service()
        self._prepare(service)
        service._repo.list_rules.return_value = [
            _rule(pattern="00021", installment_plan_id=55, category_id=None, transfer_account_id=None)
        ]
        return service


class TestCommitRecordsInstallmentCapture:
    def _prepare(self, service: ImportService) -> None:
        batch = ImportBatch()
        batch.id = 7
        service._repo.add_batch.return_value = batch
        service._txn_repo.add.side_effect = lambda data, amount_eur=None: MagicMock(
            id=100, category_id=data.category_id, type=data.type,
            bank_description=data.bank_description, amount=data.amount, amount_eur=amount_eur,
        )

    @pytest.mark.asyncio
    async def test_row_with_installment_plan_id_triggers_record_capture(self):
        service = _service()
        self._prepare(service)
        rows = [
            _commit_row(
                installment_plan_id=42,
                installment_juros=Decimal("1.00"),
                installment_duty=Decimal("0.20"),
            )
        ]

        await service.commit(_commit_request(rows))

        service._installment_plan_repo.record_capture.assert_awaited_once_with(
            42, juros=Decimal("1.00"), imposto_selo=Decimal("0.20")
        )

    @pytest.mark.asyncio
    async def test_row_without_installment_plan_id_does_not_call_record_capture(self):
        service = _service()
        self._prepare(service)
        rows = [_commit_row()]

        await service.commit(_commit_request(rows))

        service._installment_plan_repo.record_capture.assert_not_awaited()


class TestPreviewOffersToLinkUnlinkedDuplicate:
    """A re-imported installment that already exists but was never linked to its plan
    (rule-ordering bug) is offered as 'link existing' so its interest/duty get counted."""

    def _service(self, existing_id=77):
        rows = [
            _row(
                balance_after=None,
                raw_description="COMPRA 4681 SHOP (00010/2)",
                amount=Decimal("-18.21"),
                installment_juros=Decimal("0.90"),
                installment_duty=Decimal("0.04"),
            )
        ]
        service = _service(_statement(rows))
        service._txn_repo.get_existing_keys.return_value = {
            (date(2026, 6, 1), "COMPRA 4681 SHOP (00010/2)", Decimal("18.21"))
        }
        service._repo.list_rules.return_value = [
            _rule(pattern="SHOP", category_id=9, installment_plan_id=None, transfer_account_id=None),
            _rule(pattern="00010", installment_plan_id=28, category_id=None, transfer_account_id=None),
        ]
        found = MagicMock()
        found.id = existing_id
        service._txn_repo.find_unlinked_by_key.return_value = found if existing_id else None
        return service

    @pytest.mark.asyncio
    async def test_duplicate_matching_plan_rule_is_offered_for_linking(self):
        preview = await self._service().preview(1, "x.csv", b"")

        row = preview.rows[0]
        assert row.status == "duplicate"
        assert row.existing_transaction_id == 77
        assert row.installment_plan_id == 28

    @pytest.mark.asyncio
    async def test_not_offered_when_existing_transaction_already_linked(self):
        preview = await self._service(existing_id=None).preview(1, "x.csv", b"")

        assert preview.rows[0].existing_transaction_id is None
        assert preview.rows[0].installment_plan_id is None

    @pytest.mark.asyncio
    async def test_not_offered_when_no_plan_rule_matches(self):
        service = self._service()
        service._repo.list_rules.return_value = [
            _rule(pattern="SHOP", category_id=9, installment_plan_id=None, transfer_account_id=None)
        ]

        preview = await service.preview(1, "x.csv", b"")

        assert preview.rows[0].existing_transaction_id is None


class TestCommitLinksExistingTransaction:
    def _prepare(self, service: ImportService) -> None:
        batch = ImportBatch()
        batch.id = 7
        service._repo.add_batch.return_value = batch

    @pytest.mark.asyncio
    async def test_links_existing_and_records_capture_without_inserting(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.link_to_installment_plan.return_value = True
        rows = [
            _commit_row(
                existing_transaction_id=77, installment_plan_id=28,
                installment_juros=Decimal("0.90"), installment_duty=Decimal("0.04"),
            )
        ]

        result = await service.commit(_commit_request(rows))

        service._txn_repo.link_to_installment_plan.assert_awaited_once_with(77, 28, account_id=1)
        service._installment_plan_repo.record_capture.assert_awaited_once_with(
            28, juros=Decimal("0.90"), imposto_selo=Decimal("0.04")
        )
        service._txn_repo.add.assert_not_awaited()
        assert result.inserted == 0
        assert result.linked_existing == 1

    @pytest.mark.asyncio
    async def test_no_capture_when_transaction_is_already_linked_or_gone(self):
        service = _service()
        self._prepare(service)
        service._txn_repo.link_to_installment_plan.return_value = False
        rows = [_commit_row(existing_transaction_id=77, installment_plan_id=28)]

        result = await service.commit(_commit_request(rows))

        service._installment_plan_repo.record_capture.assert_not_awaited()
        assert result.linked_existing == 0


class TestCommitInsertsSupersedingRowAtZero:
    def _prepare(self, service: ImportService) -> None:
        batch = ImportBatch()
        batch.id = 7
        service._repo.add_batch.return_value = batch
        service._txn_repo.add.side_effect = lambda data, amount_eur=None: MagicMock(
            id=100, category_id=data.category_id, type=data.type,
            bank_description=data.bank_description, amount=data.amount, amount_eur=amount_eur,
        )

    @pytest.mark.asyncio
    async def test_row_is_inserted_at_zero_with_note(self):
        service = _service()
        self._prepare(service)
        rows = [_commit_row(amount=Decimal("-248.46"), supersedes_installment_plan_id=55)]

        await service.commit(_commit_request(rows))

        created = service._txn_repo.add.call_args.args[0]
        assert created.amount == Decimal("0.00")
        assert "Original amount -248.46" in created.note
        assert created.installment_plan_id == 55

    @pytest.mark.asyncio
    async def test_placeholder_deleted_after_superseding_row_inserted(self):
        service = _service()
        self._prepare(service)
        rows = [_commit_row(amount=Decimal("-248.46"), supersedes_installment_plan_id=55)]

        await service.commit(_commit_request(rows))

        service._txn_repo.delete_placeholder_for_plan.assert_awaited_once_with(55)

    @pytest.mark.asyncio
    async def test_does_not_also_call_record_capture(self):
        # A superseded original is never a "captured installment" -- record_capture
        # only applies to installment_plan_id (future installments), not
        # supersedes_installment_plan_id (the original purchase).
        service = _service()
        self._prepare(service)
        rows = [_commit_row(amount=Decimal("-248.46"), supersedes_installment_plan_id=55)]

        await service.commit(_commit_request(rows))

        service._installment_plan_repo.record_capture.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_balance_delta_excludes_superseding_row(self):
        service = _service()
        self._prepare(service)
        rows = [
            _commit_row(deduplication_hash="h1", amount=Decimal("-248.46"), supersedes_installment_plan_id=55),
            _commit_row(deduplication_hash="h2", amount=Decimal("-10.00")),
        ]

        await service.commit(_commit_request(rows))

        # Only the ordinary -10.00 row should move the balance; the superseded
        # original contributes 0, not its real -248.46 amount.
        service._account_repo.adjust_balance.assert_awaited_once_with(1, Decimal("-10.00"))


class TestMergeTags:
    def test_batch_tags_come_first_and_duplicates_collapse_case_insensitively(self):
        assert merge_tag_names(["Travel"], ["travel", "Rome", " Rome "]) == ["Travel", "Rome"]

    def test_blank_names_are_dropped(self):
        assert merge_tag_names([], ["", "  "]) == []


class TestStartedAtBooking:
    """A row with a start timestamp is booked on that day and keeps the time; posting still drives the rest."""

    def test_preview_row_keeps_the_hash_of_the_posted_date(self):
        service = _service()
        plain = _row(date_posted=date(2026, 6, 2))
        timed = _row(date_posted=date(2026, 6, 2), started_at=datetime(2026, 6, 1, 21, 5))

        (a,), (b,) = service._build_rows(1, [plain]), service._build_rows(1, [timed])

        assert a.deduplication_hash == b.deduplication_hash
        assert (a.transaction_date, b.transaction_date) == (date(2026, 6, 2), date(2026, 6, 1))

    def test_rule_date_range_uses_the_transaction_date(self):
        row = _service()._build_rows(
            1, [_row(date_posted=date(2026, 6, 2), started_at=datetime(2026, 6, 1, 21, 5))]
        )[0]
        assert _rule_matches(_rule(date_from=None, date_to=date(2026, 6, 1)), row, 1)

    @pytest.mark.asyncio
    async def test_no_balance_row_stored_on_its_posted_date_is_still_a_duplicate(self):
        service = _service()
        service._txn_repo.get_existing_keys.return_value = {
            (date(2026, 6, 2), _row().raw_description, Decimal("23.17"))
        }
        service._txn_repo.get_existing_dedup_hashes.return_value = set()
        rows = service._build_rows(
            1, [_row(date_posted=date(2026, 6, 2), balance_after=None, started_at=datetime(2026, 6, 1, 21, 5))]
        )

        await service._mark_duplicates(1, rows)

        assert rows[0].status == "duplicate"

    @pytest.mark.asyncio
    async def test_commit_books_on_the_start_date_with_its_time(self):
        service = _service()
        created, batches = TestCommitGrouped()._prepare(service)
        request = _grouped_commit_request(
            [_grouped_commit_row(date_posted=date(2026, 6, 2), started_at=datetime(2026, 6, 1, 21, 5, 9))]
        )

        await service.commit_grouped(request)

        assert created[0].date == datetime(2026, 6, 1)
        assert created[0].occurred_time == time(21, 5, 9)
        assert batches[0].period_start == date(2026, 6, 2)


class TestAccountFormatMismatch:
    """The preview warns when the account's earlier imports were all another kind of statement."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("earlier, expected", [
        ([], []),
        (["fakebank"], []),
        (["otherbank_card", "fakebank_pdf"], []),
        (["otherbank_card_pdf_full", "otherbank_card"], ["otherbank_card"]),
    ])
    async def test_preview_lists_the_other_formats(self, earlier, expected):
        service = _service(_statement([]))
        service._repo.list_account_providers.return_value = earlier

        result = await service.preview(1, "x.csv", b"data")

        service._repo.list_account_providers.assert_awaited_once_with(1)
        assert result.other_formats == expected

    @pytest.mark.parametrize("provider, family", [
        ("activobank", "activobank"),
        ("activobank_account_pdf", "activobank"),
        ("activobank_card", "activobank_card"),
        ("activobank_card_pdf_full", "activobank_card"),
        ("banco_inter_card", "banco_inter_card"),
    ])
    def test_variants_of_one_statement_share_a_family(self, provider, family):
        assert _format_family(provider) == family
