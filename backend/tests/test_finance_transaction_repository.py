import pytest
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from app.features.finance.transactions.repository import TransactionRepository
from app.features.finance.transactions.schemas import (
    TransactionCreate,
    TransactionUpdate,
    TransactionFilters,
)


def _make_session() -> AsyncMock:
    return AsyncMock(spec=AsyncSession)


def _scalar_first(value):
    r = MagicMock()
    r.scalars.return_value.first.return_value = value
    return r


def _scalar_one(value):
    r = MagicMock()
    r.scalars.return_value.one.return_value = value
    return r


def _scalar_all(values):
    r = MagicMock()
    r.scalars.return_value.all.return_value = values
    return r


def _one_result(values):
    r = MagicMock()
    r.one.return_value = values
    return r


def _rows_all(values):
    r = MagicMock()
    r.all.return_value = values
    return r


def _scalar_result(value):
    r = MagicMock()
    r.scalar.return_value = value
    return r


def _make_txn_orm(**kwargs):
    t = MagicMock()
    t.id = kwargs.get("id", 1)
    t.account_id = 1
    t.amount = kwargs.get("amount", Decimal("50"))
    t.amount_eur = kwargs.get("amount_eur", None)
    t.type = kwargs.get("type", "expense")
    t.date = kwargs.get("date", "2026-06-12")
    return t


class TestGet:
    async def test_found(self):
        session = _make_session()
        txn = _make_txn_orm()
        session.execute.return_value = _scalar_first(txn)
        assert await TransactionRepository(session).get(1) == txn

    async def test_not_found(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)
        assert await TransactionRepository(session).get(999) is None


class TestGetRelated:
    async def test_returns_counterpart_when_set_and_resolvable(self):
        session = _make_session()
        counterpart = _make_txn_orm(id=2)
        session.execute.return_value = _scalar_first(counterpart)
        transaction = _make_txn_orm(id=1)
        transaction.counterpart_transaction_id = 2
        result = await TransactionRepository(session).get_related(transaction)
        assert result == counterpart

    async def test_returns_none_when_no_counterpart(self):
        session = _make_session()
        transaction = _make_txn_orm(id=1)
        transaction.counterpart_transaction_id = None
        result = await TransactionRepository(session).get_related(transaction)
        assert result is None
        session.execute.assert_not_called()

    async def test_returns_none_when_counterpart_missing(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)
        transaction = _make_txn_orm(id=1)
        transaction.counterpart_transaction_id = 99
        result = await TransactionRepository(session).get_related(transaction)
        assert result is None


class TestGetTransferMatchCandidates:
    def _source(self, **kwargs):
        source = _make_txn_orm(
            id=kwargs.pop("id", 1),
            amount=kwargs.pop("amount", Decimal("50.00")),
            amount_eur=kwargs.pop("amount_eur", None),
            date=kwargs.pop("date", datetime(2026, 6, 12, 10, 0)),
        )
        source.account_id = kwargs.pop("account_id", 1)
        source.currency = kwargs.pop("currency", "EUR")
        source.bank_description = kwargs.pop("bank_description", None)
        return source

    async def test_returns_matching_transactions(self):
        session = _make_session()
        candidate = _make_txn_orm(id=2)
        session.execute.return_value = _scalar_all([candidate])

        result = await TransactionRepository(session).get_transfer_match_candidates(self._source())

        assert result == [candidate]

    async def test_query_excludes_self_and_matches_opposite_amount_same_day(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        await TransactionRepository(session).get_transfer_match_candidates(self._source())

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_account_id" in sql
        assert "counterpart_transaction_id" in sql
        assert "-50.00" in sql

    async def test_query_is_not_restricted_to_transfer_type(self):
        """A leg miscategorized as expense/income on import must still be a valid
        candidate -- that's the exact case this match is meant to catch."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        await TransactionRepository(session).get_transfer_match_candidates(self._source())

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.type = 'transfer'" not in sql

    async def test_query_allows_candidate_counterpart_guessed_at_source_account(self):
        """A candidate's counterpart_account_id may already be set by an import rule's
        guess rather than a confirmed link -- if that guess already points at the source
        transaction's own account, it doesn't rule the candidate out, since that's
        consistent with this transaction being the missing counterpart."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        source = self._source(account_id=7)

        await TransactionRepository(session).get_transfer_match_candidates(source)

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_account_id IS NULL OR finance.transactions.counterpart_account_id = 7" in sql

    async def test_query_excludes_already_confirmed_linked_candidates(self):
        """A candidate that already has a confirmed counterpart_transaction_id is
        genuinely already linked (to someone else, or would be a duplicate link) --
        never offered as a match."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        await TransactionRepository(session).get_transfer_match_candidates(self._source())

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_transaction_id IS NULL" in sql

    async def test_cross_currency_matches_via_amount_eur_without_bank_description(self):
        """The whole point of the cross-currency strategy is to catch a genuine
        transfer between two different institutions (e.g. a Wise EUR debit funding a
        Banco Inter BRL credit) whose bank_description text is independently
        generated by each bank and never matches -- so when the source has an
        EUR-normalized amount, the query must not require bank_description equality
        at all."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        source = self._source(amount=Decimal("100.00"), amount_eur=Decimal("100.00"), bank_description=None)

        await TransactionRepository(session).get_transfer_match_candidates(source)

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        where_clause = sql.split("WHERE", 1)[1]
        assert "bank_description" not in where_clause
        assert "amount_eur" in sql
        assert "5.00" in sql or "5.0000" in sql

    async def test_description_match_adds_amount_eur_tolerance_when_source_has_it(self):
        """Multiple same-day exchanges can share the same generic bank text (e.g.
        "Exchanged to PLN") -- when the source has a EUR-normalized amount, narrow
        candidates to those within 5% of it so an unrelated same-day exchange isn't
        offered as a false match."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        source = self._source(
            amount=Decimal("100.00"), amount_eur=Decimal("100.00"), bank_description="Exchanged to PLN"
        )

        await TransactionRepository(session).get_transfer_match_candidates(source)

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql
        assert "5.00" in sql or "5.0000" in sql

    async def test_falls_back_to_bank_description_when_source_lacks_amount_eur(self):
        """Without an EUR-normalized amount to compare (no FX rate on record for
        either leg), there'd be nothing to narrow a same-day, opposite-sign,
        different-currency match down beyond "some other currency's transaction
        exists" -- so fall back to requiring identical bank_description, same as a
        same-bank currency exchange (e.g. Revolut's "Exchanged to PLN")."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        source = self._source(amount=Decimal("100.00"), amount_eur=None, bank_description="Exchanged to PLN")

        await TransactionRepository(session).get_transfer_match_candidates(source)

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        where_clause = sql.split("WHERE", 1)[1]
        assert "amount_eur" not in where_clause
        assert "bank_description" in sql
        assert "Exchanged to PLN" in sql

    async def test_cross_currency_strategy_requires_different_currency(self):
        """The cross-currency strategy must never fire for a same-currency pair,
        which the amount-based strategy already covers more precisely."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        source = self._source(currency="EUR", amount_eur=Decimal("100.00"))

        await TransactionRepository(session).get_transfer_match_candidates(source)

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "currency !=" in sql or "!= transactions.currency" in sql or "currency <>" in sql

    async def test_query_substitutes_plan_original_amount_for_candidate_anchors(self):
        """A candidate row anchoring an installment plan (own amount zeroed -- see
        create_placeholder_for_plan) has no real amount/date of its own; the query
        must compare against InstallmentPlan.original_amount/opened_date instead."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        source = self._source(amount=Decimal("100.00"), date=datetime(2026, 6, 12, 10, 0))

        await TransactionRepository(session).get_transfer_match_candidates(source)

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "installment_plans" in sql
        assert "original_amount" in sql
        assert "opened_date" in sql
        assert "-100.00" in sql

    async def test_source_itself_a_plan_anchor_substitutes_plan_amount_and_month(self):
        """Searching for matches from the placeholder/anchor row itself (own amount
        0.00) must substitute the plan's original_amount/opened_date for the search
        target, matched by month rather than exact day."""
        session = _make_session()
        plan = MagicMock()
        plan.original_amount = Decimal("100.00")
        plan.opened_date = date(2026, 6, 1)
        session.execute.side_effect = [_scalar_first(plan), _scalar_all([])]
        source = self._source(amount=Decimal("0.00"), date=datetime(2026, 6, 1, 0, 0))
        source.installment_plan_id = 5

        await TransactionRepository(session).get_transfer_match_candidates(source)

        query = session.execute.call_args_list[1].args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "-100.00" in sql
        assert "EXTRACT" in sql.upper()

    async def test_source_plan_anchor_substitutes_original_amount_into_cross_currency_check(self):
        """A plan anchor's own amount_eur is zeroed along with its amount -- the
        cross-currency EUR-normalized comparison must use the plan's original_amount
        (always EUR, per create_placeholder_for_plan) instead of the zeroed
        amount_eur, or a cross-currency counterpart (e.g. a BRL transfer funding a
        EUR installment plan) can never be found."""
        session = _make_session()
        plan = MagicMock()
        plan.original_amount = Decimal("376.40")
        plan.opened_date = date(2026, 4, 1)
        session.execute.side_effect = [_scalar_first(plan), _scalar_all([])]
        source = self._source(amount=Decimal("0.00"), amount_eur=Decimal("0.00"), date=datetime(2026, 4, 11, 0, 0))
        source.installment_plan_id = 5

        await TransactionRepository(session).get_transfer_match_candidates(source)

        query = session.execute.call_args_list[1].args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "376.40" in sql
        assert "18.82" in sql or "18.8200" in sql

    async def test_source_zero_amount_without_plan_link_is_not_treated_as_anchor(self):
        """A genuinely zero-amount transaction with no installment_plan_id must not
        trigger the plan lookup or substitution -- only one query is executed."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        source = self._source(amount=Decimal("0.00"))
        source.installment_plan_id = None

        await TransactionRepository(session).get_transfer_match_candidates(source)

        assert session.execute.call_count == 1


class TestSetCounterpartTransaction:
    async def test_updates_the_column(self):
        session = _make_session()

        await TransactionRepository(session).set_counterpart_transaction(1, 2)

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "UPDATE finance.transactions SET counterpart_transaction_id=2" in sql
        assert "transactions.id = 1" in sql
        session.commit.assert_awaited_once()

    async def test_can_clear_the_column(self):
        session = _make_session()

        await TransactionRepository(session).set_counterpart_transaction(1, None)

        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_transaction_id=NULL" in sql


class TestList:
    async def test_no_filters(self):
        session = _make_session()
        txns = [_make_txn_orm(id=i) for i in range(3)]
        session.execute.return_value = _scalar_all(txns)
        result = await TransactionRepository(session).list(TransactionFilters())
        assert len(result) == 3

    async def test_type_filter(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(type="income"))
        session.execute.assert_called_once()

    async def test_category_id_filter(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(category_id=2))
        session.execute.assert_called_once()

    async def test_tags_filter(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(tags=["Travel"]))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "finance.tags" in sql

    async def test_multiple_tags_filter_defaults_to_requiring_all(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(tags=["Travel", "Barcelona"]))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        # One EXISTS subquery per tag, ANDed together (not one IN-based OR subquery).
        assert sql.count("EXISTS") == 2
        assert "lower(finance.tags.name) = 'travel'" in sql
        assert "lower(finance.tags.name) = 'barcelona'" in sql
        assert " IN " not in sql

    async def test_multiple_tags_filter_any_mode_uses_or(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(
            TransactionFilters(tags=["Travel", "Barcelona"], tags_mode="any")
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert sql.count("EXISTS") == 1
        assert " IN " in sql

    async def test_multiple_tags_filter_none_mode_negates_the_or(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(
            TransactionFilters(tags=["Travel", "Barcelona"], tags_mode="none")
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        # One NOT EXISTS: untagged transactions match too.
        assert sql.count("NOT (EXISTS") == 1
        assert sql.count("EXISTS") == 1
        assert "lower(finance.tags.name) IN ('travel', 'barcelona')" in sql

    async def test_uncategorized_filter(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(uncategorized=True))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.category_id IS NULL" in sql

    async def test_uncategorized_filter_takes_precedence_over_category_id(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(category_id=2, uncategorized=True))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.category_id IS NULL" in sql
        assert "transactions.category_id = " not in sql

    async def test_account_id_filter(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(account_id=1))
        session.execute.assert_called_once()

    async def test_merchant_filter(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(merchant="Shop"))
        session.execute.assert_called_once()

    async def test_search_filter_matches_description_merchant_or_bank_description(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(search="Revolut"))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        where = sql[sql.lower().index("where"):].lower()
        assert "coalesce" not in where
        for column in ("description", "merchant", "bank_description"):
            assert f"lower(finance.transactions.{column}) like lower('%revolut%')" in where

    async def test_unconfirmed_transfer_filter(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(unconfirmed_transfer=True))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.type = 'transfer'" in sql
        assert "transactions.counterpart_transaction_id IS NULL" in sql

    async def test_unconfirmed_transfer_filter_excludes_confirmed_installment_plan_rows(self):
        """A plan's installment captures shouldn't surface as unresolved transfers
        once their plan's anchor row has been confirmed as a transfer -- the plan
        itself is already resolved, even though each capture carries no counterpart
        of its own."""
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(unconfirmed_transfer=True))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "installment_plan_id" in sql
        assert "EXISTS" in sql

    async def test_amount_range_filter_uses_absolute_native_amount_for_a_currency(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(
            TransactionFilters(currency="BRL", min_amount=Decimal("10"), max_amount=Decimal("50"))
        )
        sql = str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert "abs(finance.transactions.amount) >= 10" in sql
        assert "abs(finance.transactions.amount) <= 50" in sql

    async def test_amount_range_filter_uses_eur_amount_without_a_currency(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(min_amount=Decimal("10")))
        sql = str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert "abs(finance.transactions.amount_eur) >= 10" in sql
        assert "abs(finance.transactions.amount_eur) <=" not in sql

    async def test_no_amount_bounds_adds_no_amount_condition(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters())
        sql = str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert "abs(" not in sql

    async def test_date_range_filter(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30)
        ))
        session.execute.assert_called_once()

    async def test_period_filter_applied_when_no_to_date(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(period="this month"))
        session.execute.assert_called_once()

    async def test_all_time_period_adds_no_date_condition(self):
        from sqlalchemy.dialects import postgresql
        from app.features.finance.transactions.repository import _filter_conditions

        conditions = _filter_conditions(TransactionFilters(period="all time"))
        sql = " ".join(str(c.compile(dialect=postgresql.dialect())) for c in conditions)
        assert "finance.transactions.date" not in sql

    async def test_offset_applied(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(offset=20))
        session.execute.assert_called_once()

    async def test_global_currency_does_not_filter_by_currency(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(currency="GLOBAL"))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.currency =" not in sql

    async def test_default_sort_is_date_desc(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters())
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True})).upper()
        assert "ORDER BY FINANCE.TRANSACTIONS.DATE DESC" in sql

    async def test_sort_by_amount_asc(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(sort="amount_asc"))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True})).upper()
        assert "ORDER BY FINANCE.TRANSACTIONS.AMOUNT ASC" in sql

    async def test_sort_by_name_uses_coalesce(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).list(TransactionFilters(sort="name_asc"))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True})).upper()
        assert "COALESCE" in sql
        assert "ASC" in sql


class TestGetFilteredSum:
    async def test_returns_net_signed_total(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("120.00"), 5))
        total, count = await TransactionRepository(session).get_filtered_sum(TransactionFilters())
        assert total == Decimal("120.00")
        assert count == 5

    async def test_no_currency_filter_sums_amount_eur(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_filtered_sum(TransactionFilters(currency=None))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql

    async def test_explicit_currency_sums_native_amount_and_filters(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_filtered_sum(TransactionFilters(currency="USD"))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" not in sql
        assert "transactions.currency = " in sql

    async def test_applies_same_filters_as_list(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_filtered_sum(
            TransactionFilters(type="expense", category_id=3)
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "expense" in sql
        assert "transactions.category_id = " in sql


class TestGetFilteredSumByCurrency:
    async def test_groups_native_amounts_by_currency(self):
        session = _make_session()
        session.execute.return_value = _rows_all([
            ("EUR", Decimal("200.00"), 5), ("USD", Decimal("-50.00"), 2),
        ])
        rows = await TransactionRepository(session).get_filtered_sum_by_currency(TransactionFilters())
        assert rows == [("EUR", Decimal("200.00"), 5), ("USD", Decimal("-50.00"), 2)]

    async def test_groups_by_currency_column_and_sums_native_amount(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_filtered_sum_by_currency(TransactionFilters())
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "GROUP BY finance.transactions.currency" in sql
        assert "amount_eur" not in sql


class TestCreate:
    """create() re-selects with selectinload(Transaction.tags) after commit (instead
    of session.refresh()) since a plain refresh() leaves the tags relationship
    expired, causing a lazy-load MissingGreenlet crash later when the async
    response is serialized -- see TaskRepository.create_task for the established
    pattern this mirrors. Tests assert on the object passed to session.add() to
    check construction-time fields (amount_eur, tags) independently of the
    mocked re-select's return value."""

    async def test_adds_commits_and_reselects_with_tags(self):
        session = _make_session()
        txn = _make_txn_orm()
        session.execute.return_value = _scalar_one(txn)
        data = TransactionCreate(
            account_id=1, date="2026-06-12T10:00:00",
            amount=Decimal("50"), currency="EUR", type="expense",
        )
        result = await TransactionRepository(session).create(data)
        session.add.assert_called_once()
        session.commit.assert_called_once()
        assert result == txn

    async def test_sets_amount_eur_on_created_transaction(self):
        session = _make_session()
        session.execute.return_value = _scalar_one(_make_txn_orm())
        data = TransactionCreate(
            account_id=1, date="2026-06-12T10:00:00",
            amount=Decimal("50"), currency="USD", type="expense",
        )
        await TransactionRepository(session).create(data, amount_eur=Decimal("45.00"))
        created = session.add.call_args.args[0]
        assert created.amount_eur == Decimal("45.00")

    async def test_normalizes_amount_eur_sign_to_match_amount(self):
        session = _make_session()
        session.execute.return_value = _scalar_one(_make_txn_orm())
        data = TransactionCreate(
            account_id=1, date="2026-06-12T10:00:00",
            amount=Decimal("-50"), currency="USD", type="income",
        )
        await TransactionRepository(session).create(data, amount_eur=Decimal("45.00"))
        created = session.add.call_args.args[0]
        assert created.amount_eur == Decimal("-45.00")

    async def test_resolves_tags_by_name(self):
        session = _make_session()
        session.execute.side_effect = [_scalar_first(None), _scalar_one(_make_txn_orm())]
        data = TransactionCreate(
            account_id=1, date="2026-06-12T10:00:00",
            amount=Decimal("50"), currency="EUR", type="expense", tags=["Travel"],
        )
        await TransactionRepository(session).create(data)
        created = session.add.call_args.args[0]
        assert [t.name for t in created.tags] == ["travel"]


class TestUpdate:
    """update() re-selects with selectinload(Transaction.tags) after commit (same
    reasoning as TestCreate above) instead of session.refresh(). The mutated
    transaction object from the initial get() is reused as the final re-select's
    mocked return, since setattr() already mutated it in place by the time the
    second query would run for real."""

    async def test_returns_none_when_not_found(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)
        result = await TransactionRepository(session).update(999, TransactionUpdate())
        assert result is None
        session.commit.assert_not_called()

    async def test_applies_fields_and_commits(self):
        session = _make_session()
        txn = _make_txn_orm()
        session.execute.side_effect = [_scalar_first(txn), _scalar_one(txn)]
        await TransactionRepository(session).update(1, TransactionUpdate(merchant="NewShop"))
        session.commit.assert_called_once()

    async def test_leaves_amount_eur_untouched_when_not_recomputing(self):
        session = _make_session()
        txn = _make_txn_orm()
        txn.amount_eur = Decimal("10.00")
        session.execute.side_effect = [_scalar_first(txn), _scalar_one(txn)]
        result = await TransactionRepository(session).update(1, TransactionUpdate(merchant="NewShop"))
        assert result.amount_eur == Decimal("10.00")

    async def test_sets_amount_eur_when_recomputing(self):
        session = _make_session()
        txn = _make_txn_orm()
        session.execute.side_effect = [_scalar_first(txn), _scalar_one(txn)]
        result = await TransactionRepository(session).update(
            1, TransactionUpdate(amount=Decimal("99")),
            amount_eur=Decimal("88.00"), recompute_amount_eur=True,
        )
        assert result.amount_eur == Decimal("88.00")

    async def test_normalizes_amount_eur_sign_to_match_new_amount(self):
        session = _make_session()
        txn = _make_txn_orm()
        session.execute.side_effect = [_scalar_first(txn), _scalar_one(txn)]
        result = await TransactionRepository(session).update(
            1, TransactionUpdate(amount=Decimal("-99")),
            amount_eur=Decimal("88.00"), recompute_amount_eur=True,
        )
        assert result.amount_eur == Decimal("-88.00")

    async def test_updates_tags_when_provided(self):
        session = _make_session()
        txn = _make_txn_orm()
        session.execute.side_effect = [_scalar_first(txn), _scalar_first(None), _scalar_one(txn)]
        await TransactionRepository(session).update(1, TransactionUpdate(tags=["Work"]))
        assert [t.name for t in txn.tags] == ["work"]

    async def test_leaves_tags_untouched_when_not_provided(self):
        session = _make_session()
        txn = _make_txn_orm()
        txn.tags = ["existing"]
        session.execute.return_value = _scalar_first(txn)
        await TransactionRepository(session).update(1, TransactionUpdate(merchant="NewShop"))
        assert txn.tags == ["existing"]


class TestUnlinkInstallmentPlan:
    async def test_clears_installment_plan_id_and_commits(self):
        session = _make_session()
        txn = _make_txn_orm()
        txn.installment_plan_id = 5
        session.execute.return_value = _scalar_first(txn)
        result = await TransactionRepository(session).unlink_installment_plan(1)
        assert result.installment_plan_id is None
        session.commit.assert_called_once()

    async def test_returns_none_when_not_found(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)
        result = await TransactionRepository(session).unlink_installment_plan(999)
        assert result is None
        session.commit.assert_not_called()


class TestDelete:
    async def test_returns_false_when_not_found(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)
        assert await TransactionRepository(session).delete(999) is False

    async def test_deletes_and_returns_true(self):
        session = _make_session()
        txn = _make_txn_orm()
        session.execute.return_value = _scalar_first(txn)
        assert await TransactionRepository(session).delete(1) is True
        session.delete.assert_called_once_with(txn)
        session.commit.assert_called_once()


class TestGetSpendingTotal:
    async def test_returns_total_and_count(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("150.00"), 3))
        total, count = await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        assert total == Decimal("150.00")
        assert count == 3

    async def test_returns_zero_when_no_results(self):
        session = _make_session()
        session.execute.return_value = _one_result((0, 0))
        total, count = await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        assert total == Decimal("0")
        assert count == 0

    async def test_optional_filters_passed(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            category_id=1,
            account_id=2,
            merchant="Shop",
        )
        session.execute.assert_called_once()

    async def test_transaction_type_defaults_to_expense(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        query = session.execute.call_args.args[0]
        assert "expense" in str(query.compile(compile_kwargs={"literal_binds": True}))

    async def test_expense_query_excludes_auto_mirror_rows_from_spend(self):
        """A mirror row always has its own counterpart_transaction_id set (pointing
        back at the source leg that spawned it), so it's excluded from spend by the
        same counterpart_transaction_id check as any other confirmed transfer -- no
        separate condition needed."""
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_transaction_id" in sql

    async def test_transaction_type_income_override(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("500.00"), 1))
        total, count = await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            transaction_type="income",
        )
        query = session.execute.call_args.args[0]
        assert "income" in str(query.compile(compile_kwargs={"literal_binds": True}))
        assert total == Decimal("500.00")
        assert count == 1

    async def test_expense_query_counts_untracked_transfers_as_spend(self):
        """A transfer with no confirmed counterpart_transaction_id has no verified
        evidence it landed in another tracked account, so it should be included in
        "expense" totals alongside real expenses."""
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "transfer" in sql
        assert "counterpart_transaction_id" in sql

    async def test_expense_query_excludes_positive_amount_transfers_from_spend(self):
        """A positive-amount untracked transfer (e.g. a Revolut top-up funded from an
        external card) is money coming in, never spend, regardless of counterpart state."""
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount" in sql and "< 0" in sql

    async def test_income_query_does_not_consider_transfers(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            transaction_type="income",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_account_id" not in sql

    async def test_expense_query_excludes_installments_of_a_confirmed_transfer_plan(self):
        """Once a plan's zeroed anchor row is confirmed as a transfer, its monthly
        installment captures shouldn't count as spend either, even though each one
        is its own real, non-zero debit."""
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "installment_plan_id" in sql
        assert "EXISTS" in sql

    async def test_global_currency_sums_amount_eur_across_all_currencies(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("300.00"), 5))
        total, count = await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            currency="GLOBAL",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql
        assert "transactions.currency =" not in sql
        assert total == Decimal("300.00")
        assert count == 5


class TestGetTopExpenses:
    async def test_returns_list(self):
        session = _make_session()
        txns = [_make_txn_orm(id=i) for i in range(3)]
        session.execute.return_value = _scalar_all(txns)
        result = await TransactionRepository(session).get_top_expenses(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            top_n=5,
        )
        assert len(result) == 3

    async def test_category_filter_optional(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).get_top_expenses(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            top_n=5,
            category_id=1,
        )
        session.execute.assert_called_once()

    async def test_includes_untracked_transfers(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).get_top_expenses(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            top_n=5,
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_account_id" in sql

    async def test_global_currency_orders_by_amount_eur(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).get_top_expenses(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            top_n=5,
            currency="GLOBAL",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql
        assert "transactions.currency =" not in sql

    async def test_eager_loads_tags(self):
        # TransactionRead reads .tags; without selectinload that lazy-loads in
        # async code and raises MissingGreenlet (500 on GET /finance/transactions/top).
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).get_top_expenses(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            top_n=5,
        )
        query = session.execute.call_args.args[0]
        assert any("Transaction.tags" in str(opt.path) for opt in query._with_options)


class TestGetSpendingByCategory:
    async def test_includes_untracked_transfers(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_spending_by_category(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_transaction_id" in sql

    async def test_global_currency_sums_amount_eur(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_spending_by_category(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            currency="GLOBAL",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql
        assert "transactions.currency =" not in sql


class TestFindNearAmount:
    async def test_returns_id_day_label_and_amount(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = [(7, datetime(2026, 11, 27), "Decathlon", Decimal("154.40"))]
        session.execute.return_value = result
        found = await TransactionRepository(session).find_near_amount(
            5, {Decimal("154.40")}, date(2026, 11, 20), date(2026, 12, 4)
        )
        assert found == [(7, date(2026, 11, 27), "Decathlon", Decimal("154.40"))]

    async def test_empty_amounts_short_circuits(self):
        session = _make_session()
        assert await TransactionRepository(session).find_near_amount(5, set(), date(2026, 1, 1), date(2026, 1, 2)) == []
        session.execute.assert_not_called()

    async def test_filters_by_account_amount_and_range(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).find_near_amount(5, {Decimal("1.50")}, date(2026, 1, 1), date(2026, 1, 9))
        sql = str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert "account_id = 5" in sql
        assert "abs(" in sql
        assert "2026-01-01" in sql and "2026-01-09" in sql


class TestGetExistingKeys:
    async def test_returns_matching_keys(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = [
            (datetime(2026, 7, 3), "COMPRA 4681 Cars on Booking Amsterdam", Decimal("248.46")),
        ]
        session.execute.return_value = result
        keys = await TransactionRepository(session).get_existing_keys(5, {date(2026, 7, 3)})
        assert keys == {(date(2026, 7, 3), "COMPRA 4681 Cars on Booking Amsterdam", Decimal("248.46"))}

    async def test_empty_dates_short_circuits(self):
        session = _make_session()
        keys = await TransactionRepository(session).get_existing_keys(5, set())
        assert keys == set()
        session.execute.assert_not_called()

    async def test_filters_by_account_and_date(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_existing_keys(5, {date(2026, 7, 3)})
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "account_id" in sql
        assert "bank_description" in sql


class TestGetSpendingByAccount:
    async def test_includes_untracked_transfers(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_spending_by_account(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_transaction_id" in sql

    async def test_global_currency_sums_amount_eur(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_spending_by_account(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            currency="GLOBAL",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql
        assert "transactions.currency =" not in sql

    async def test_returns_rows(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = [(1, "Checking", Decimal("120.00"), 4)]
        session.execute.return_value = result
        rows = await TransactionRepository(session).get_spending_by_account(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
        )
        assert rows == [(1, "Checking", Decimal("120.00"), 4)]


class TestGetLedgerEvents:
    async def test_returns_signed_deltas_for_income_and_expense(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = [
            (1, datetime(2026, 6, 1), Decimal("100.00")),
            (1, datetime(2026, 6, 2), Decimal("-30.00")),
        ]
        session.execute.return_value = result
        events = await TransactionRepository(session).get_ledger_events(date(2026, 6, 30))
        assert events == [
            (1, date(2026, 6, 1), Decimal("100.00")),
            (1, date(2026, 6, 2), Decimal("-30.00")),
        ]

    async def test_query_never_reaches_into_a_counterpart_account(self):
        """Every event is this account's own row moving its own balance --
        counterpart_account_id is pure linking metadata, never a second account's
        balance mutation (see TransactionService.create's note), so the query must
        never union in a synthetic counterpart-crediting leg."""
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_ledger_events(date(2026, 6, 30))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "UNION" not in sql.upper()
        assert "counterpart_account_id" not in sql

    async def test_global_currency_uses_amount_eur(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_ledger_events(date(2026, 6, 30), currency="GLOBAL")
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql
        assert "transactions.currency =" not in sql

    async def test_expense_amounts_are_negated_income_and_transfer_used_as_is(self):
        """expense stores an unsigned magnitude (negated to debit); income and
        transfer both already store their real signed delta directly, so the CASE
        expression must only flip sign for expense (see
        TransactionService._account_delta)."""
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_ledger_events(date(2026, 6, 30))
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True})).lower()
        assert "case when (finance.transactions.type = 'expense')" in sql


class TestGetLedgerEventsWindow:
    async def test_from_date_adds_a_lower_bound(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_ledger_events(
            date(2026, 6, 30), from_date=date(2026, 6, 1)
        )
        sql = str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.date >= '2026-06-01'" in sql

    async def test_no_lower_bound_by_default(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_ledger_events(date(2026, 6, 30))
        sql = str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.date >=" not in sql


class TestGetLedgerTotalBefore:
    async def test_returns_the_sql_sum_as_decimal(self):
        session = _make_session()
        result = MagicMock()
        result.scalar.return_value = Decimal("1234.50")
        session.execute.return_value = result
        total = await TransactionRepository(session).get_ledger_total_before(date(2026, 6, 1))
        assert total == Decimal("1234.50")

    async def test_sums_the_same_signed_delta_strictly_before_the_date(self):
        session = _make_session()
        result = MagicMock()
        result.scalar.return_value = 0
        session.execute.return_value = result
        await TransactionRepository(session).get_ledger_total_before(date(2026, 6, 1))
        sql = str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True})).lower()
        assert "sum(case when (finance.transactions.type = 'expense')" in sql
        assert "finance.transactions.date < '2026-06-01'" in sql
        assert "finance.transactions.currency = 'eur'" in sql

    async def test_global_currency_uses_amount_eur_without_currency_filter(self):
        session = _make_session()
        result = MagicMock()
        result.scalar.return_value = 0
        session.execute.return_value = result
        await TransactionRepository(session).get_ledger_total_before(date(2026, 6, 1), currency="GLOBAL")
        sql = str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql
        assert "transactions.currency =" not in sql


class TestGetMirror:
    async def test_returns_mirror_row(self):
        session = _make_session()
        mirror = _make_txn_orm(id=11)
        session.execute.return_value = _scalar_first(mirror)
        result = await TransactionRepository(session).get_mirror(10)
        assert result is mirror

    async def test_returns_none_when_no_mirror_exists(self):
        session = _make_session()
        session.execute.return_value = _scalar_first(None)
        assert await TransactionRepository(session).get_mirror(10) is None


class TestGetSpendingOverTime:
    async def test_formats_day_buckets(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = [(datetime(2026, 6, 5), Decimal("30.00"))]
        session.execute.return_value = result
        rows = await TransactionRepository(session).get_spending_over_time(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            group_by="day",
        )
        assert rows == [("2026-06-05", Decimal("30.00"))]

    async def test_formats_month_buckets(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = [(datetime(2026, 6, 1), Decimal("120.00"))]
        session.execute.return_value = result
        rows = await TransactionRepository(session).get_spending_over_time(
            from_date=date(2026, 1, 1),
            to_date=date(2026, 12, 31),
            group_by="month",
        )
        assert rows == [("2026-06", Decimal("120.00"))]

    async def test_does_not_cap_result_rows(self):
        """Unlike a raw transaction fetch, the aggregate query has no LIMIT --
        every bucket in the date range comes back regardless of transaction volume."""
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_spending_over_time(
            from_date=date(2026, 1, 1),
            to_date=date(2026, 12, 31),
            group_by="month",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "LIMIT" not in sql.upper()
        assert "date_trunc" in sql.lower()

    async def test_global_currency_sums_amount_eur(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_spending_over_time(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            group_by="day",
            currency="GLOBAL",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "amount_eur" in sql
        assert "transactions.currency =" not in sql

    async def test_transaction_type_income_does_not_consider_transfers(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_spending_over_time(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            group_by="day",
            transaction_type="income",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "counterpart_account_id" not in sql


class TestGetTransactionCounts:
    async def test_formats_month_buckets_with_counts(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = [(datetime(2026, 6, 1), 5, 0, None)]
        session.execute.return_value = result
        rows = await TransactionRepository(session).get_transaction_counts(
            from_date=date(2026, 1, 1),
            to_date=date(2026, 12, 31),
            group_by="month",
        )
        assert rows == [("2026-06", 5, 0, [])]

    async def test_formats_day_buckets(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = [
            (datetime(2026, 6, 5), 2, 1, [{"id": 3, "name": "Wise EUR"}])
        ]
        session.execute.return_value = result
        rows = await TransactionRepository(session).get_transaction_counts(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            group_by="day",
        )
        assert rows == [("2026-06-05", 2, 1, [{"id": 3, "name": "Wise EUR"}])]

    async def test_counts_regardless_of_type(self):
        """Unlike get_spending_over_time, no type/currency filtering in the WHERE
        clause -- every transaction (income, expense, transfer) contributes to the
        total count. (The CASE expression legitimately references `type` to flag
        unmatched transfers, but that's a SELECT column, not a filter.)"""
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_transaction_counts(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            group_by="day",
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        # The FILTER subclause on the missing-accounts aggregate also contains a
        # "WHERE", so isolate the query's own WHERE by taking the last occurrence
        # before GROUP BY rather than the first.
        before_group_by = sql.split("GROUP BY", 1)[0]
        where_clause = before_group_by.rsplit("WHERE", 1)[1]
        assert "transactions.type =" not in where_clause
        assert "transactions.currency =" not in where_clause

    async def test_filters_by_account(self):
        session = _make_session()
        result = MagicMock()
        result.all.return_value = []
        session.execute.return_value = result
        await TransactionRepository(session).get_transaction_counts(
            from_date=date(2026, 6, 1),
            to_date=date(2026, 6, 30),
            group_by="day",
            account_id=7,
        )
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.account_id = 7" in sql


class TestGetEarliestTransactionDate:
    async def test_returns_date_of_earliest_transaction(self):
        session = _make_session()
        result = MagicMock()
        result.scalar.return_value = datetime(2025, 3, 4, 12, 0)
        session.execute.return_value = result
        value = await TransactionRepository(session).get_earliest_transaction_date()
        assert value == date(2025, 3, 4)

    async def test_returns_none_when_no_transactions(self):
        session = _make_session()
        result = MagicMock()
        result.scalar.return_value = None
        session.execute.return_value = result
        value = await TransactionRepository(session).get_earliest_transaction_date()
        assert value is None

    async def test_filters_by_account(self):
        session = _make_session()
        result = MagicMock()
        result.scalar.return_value = None
        session.execute.return_value = result
        await TransactionRepository(session).get_earliest_transaction_date(account_id=3)
        query = session.execute.call_args.args[0]
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.account_id = 3" in sql


class TestMissingAmountEur:
    async def test_list_missing_amount_eur_returns_rows(self):
        session = _make_session()
        txns = [_make_txn_orm(id=i) for i in range(2)]
        session.execute.return_value = _scalar_all(txns)
        result = await TransactionRepository(session).list_missing_amount_eur(limit=10)
        assert len(result) == 2

    async def test_set_amount_eur_commits(self):
        session = _make_session()
        result_proxy = MagicMock()
        session.execute.return_value = result_proxy
        await TransactionRepository(session).set_amount_eur(1, Decimal("12.00"), Decimal("12.00"))
        session.commit.assert_called_once()

    async def test_set_amount_eur_normalizes_sign_to_match_amount(self):
        session = _make_session()
        session.execute.return_value = MagicMock()
        await TransactionRepository(session).set_amount_eur(1, Decimal("-12.00"), Decimal("10.00"))
        stmt = session.execute.call_args.args[0]
        compiled = stmt.compile(compile_kwargs={"literal_binds": True})
        assert "amount_eur=-10.00" in str(compiled).replace(" ", "")

    async def test_count_missing_amount_eur_returns_count(self):
        session = _make_session()
        result = MagicMock()
        result.scalar_one.return_value = 7
        session.execute.return_value = result
        count = await TransactionRepository(session).count_missing_amount_eur()
        assert count == 7


class TestSpendSumsUseMagnitude:
    """Unmatched outgoing transfers count as spend but are stored with a negative
    amount, while expenses are stored as positive magnitudes. Summing the raw column
    let transfers cancel expenses (a negative "Spent" total)."""

    async def _sql(self, session) -> str:
        return str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))

    async def test_spending_total(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(date(2026, 10, 1), date(2026, 10, 31))
        assert "sum(abs(finance.transactions.amount))" in (await self._sql(session)).lower()

    async def test_spending_total_income_is_not_abs(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            date(2026, 10, 1), date(2026, 10, 31), transaction_type="income"
        )
        assert "abs(" not in (await self._sql(session)).lower()

    async def test_spending_by_category(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_by_category(date(2026, 10, 1), date(2026, 10, 31))
        assert "sum(abs(finance.transactions.amount))" in (await self._sql(session)).lower()

    async def test_spending_over_time(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_over_time(date(2026, 10, 1), date(2026, 10, 31), "month")
        assert "sum(abs(finance.transactions.amount))" in (await self._sql(session)).lower()

    async def test_spending_by_account(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_by_account(date(2026, 10, 1), date(2026, 10, 31))
        assert "sum(abs(finance.transactions.amount))" in (await self._sql(session)).lower()


class TestSumAccountDeltaFrom:
    @pytest.mark.asyncio
    async def test_returns_net_signed_total(self):
        session = _make_session()
        result = MagicMock()
        result.scalar_one.return_value = Decimal("-40.00")
        session.execute.return_value = result

        total = await TransactionRepository(session).sum_account_delta_from(5, date(2026, 11, 1))

        assert total == Decimal("-40.00")

    @pytest.mark.asyncio
    async def test_query_binds_a_datetime_that_the_local_column_accepts(self):
        """LocalDateTime.process_bind_param needs a datetime (it reads .tzinfo); a bare date
        would only blow up against a real dialect, never against a mocked session."""
        from sqlalchemy.dialects import postgresql

        session = _make_session()
        result = MagicMock()
        result.scalar_one.return_value = Decimal("0")
        session.execute.return_value = result

        await TransactionRepository(session).sum_account_delta_from(5, date(2026, 11, 1))

        stmt = session.execute.await_args.args[0]
        compiled = stmt.compile(dialect=postgresql.dialect())
        assert all(not (type(v) is date) for v in compiled.params.values())
        assert datetime(2026, 11, 1) in compiled.params.values()


class TestAnalyticsTagFilter:
    """The analytics aggregates scope to tags with the same AND/OR rules as the list."""

    @staticmethod
    def _sql(session) -> str:
        return str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))

    async def test_spending_total_requires_all_tags_by_default(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), tags=["Travel", "Rome"]
        )
        sql = self._sql(session)
        # One tag-name subquery per tag, ANDed (the spend condition has its own EXISTS).
        assert sql.count("lower(finance.tags.name) =") == 2
        assert "IN (" not in sql.split("finance.tags")[-1]

    async def test_spending_total_any_mode_uses_single_in(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), tags=["Travel", "Work"], tags_mode="any"
        )
        sql = self._sql(session)
        assert sql.count("finance.tags.name") == 1
        assert "lower(finance.tags.name) IN ('travel', 'work')" in sql

    async def test_no_tags_adds_no_tag_subquery(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30)
        )
        assert "finance.tags" not in self._sql(session)

    async def test_by_category_filters_by_tag(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_by_category(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), tags=["Travel"]
        )
        assert "lower(finance.tags.name) = 'travel'" in self._sql(session)

    async def test_over_time_filters_by_tag(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_over_time(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), group_by="day", tags=["Travel"]
        )
        assert "lower(finance.tags.name) = 'travel'" in self._sql(session)

    async def test_top_expenses_filters_by_tag(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])
        await TransactionRepository(session).get_top_expenses(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), top_n=5, tags=["Travel"]
        )
        assert "lower(finance.tags.name) = 'travel'" in self._sql(session)

    async def test_tag_names_compare_case_insensitively(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("0"), 0))
        await TransactionRepository(session).get_spending_total(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), tags=["TRAVEL"]
        )
        assert "lower(finance.tags.name) = 'travel'" in self._sql(session)


class TestBudgetedTagExclusion:
    @staticmethod
    def _sql(session) -> str:
        return str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))

    async def test_by_category_excludes_transactions_with_budgeted_tags(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_by_category(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), exclude_tag_ids=[5, 6]
        )
        sql = self._sql(session)
        assert "NOT (EXISTS" in sql
        assert "finance.tags.id IN (5, 6)" in sql

    async def test_by_category_without_exclusion_is_unchanged(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_by_category(
            from_date=date(2026, 6, 1), to_date=date(2026, 6, 30)
        )
        assert "finance.tags" not in self._sql(session)

    async def test_tag_budget_spending_leaves_out_older_budget_overlap(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("80.00"), 2))
        total, overlap = await TransactionRepository(session).get_tag_budget_spending(
            date(2026, 6, 1), date(2026, 6, 30), tag_id=6, older_tag_ids=[5]
        )
        sql = self._sql(session)
        assert (total, overlap) == (Decimal("80.00"), 2)
        assert "finance.tags.id = 6" in sql
        assert "finance.tags.id IN (5)" in sql

    async def test_tag_budget_spending_without_older_tags_has_no_overlap_filter(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("10.00"), 0))
        await TransactionRepository(session).get_tag_budget_spending(
            date(2026, 6, 1), date(2026, 6, 30), tag_id=5, older_tag_ids=[]
        )
        assert "IN (" not in self._sql(session)


def _pg_sql(stmt) -> str:
    from sqlalchemy.dialects import postgresql
    return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


class TestBulkEditQueries:
    async def test_list_matching_applies_every_filter_without_paging(self):
        from app.features.finance.transactions.schemas import TransactionQuery
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        await TransactionRepository(session).list_matching(
            TransactionQuery(search="uber", tags=["travel"], min_amount=Decimal("5")), limit=2000,
        )

        sql = _pg_sql(session.execute.call_args.args[0])
        assert "ILIKE '%%uber%%'" in sql and "lower(finance.tags.name) = 'travel'" in sql
        assert "abs(finance.transactions.amount_eur) >= 5" in sql
        assert "LIMIT 2000" in sql and "OFFSET" not in sql

    async def test_get_auto_transfer_ids_skips_the_query_for_no_ids(self):
        session = _make_session()
        assert await TransactionRepository(session).get_auto_transfer_ids([]) == set()
        session.execute.assert_not_awaited()


class TestApplyBulkWrite:
    def _repo(self, session):
        repo = TransactionRepository(session)
        repo._tag_repo = AsyncMock()
        return repo

    async def test_writes_everything_in_one_commit(self):
        from app.features.finance.transactions.bulk_edit import BulkWrite
        session = _make_session()
        removable = MagicMock()
        removable.all.return_value = [(7, "work")]
        session.execute.side_effect = [MagicMock(), removable, MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()]
        repo = self._repo(session)
        tag = MagicMock()
        tag.name, tag.id = "travel", 3
        repo._tag_repo.resolve_tags.return_value = [tag]
        write = BulkWrite()
        write.add_tags["travel"] += [1, 2]
        write.remove_tags["work"] += [1]
        write.categories[None] += [1]
        write.merchants["Uber"] += [2]
        write.accounts[5] += [1, 2]
        write.unlink_ids.update({1, 9})

        await repo.apply_bulk_write(write)

        sqls = [_pg_sql(c.args[0]) for c in session.execute.call_args_list]
        assert "INSERT INTO finance.transactions_tags" in sqls[0] and "ON CONFLICT DO NOTHING" in sqls[0]
        assert "(1, 3)" in sqls[0] and "(2, 3)" in sqls[0]
        assert "DELETE FROM finance.transactions_tags" in sqls[2] and "tag_id = 7" in sqls[2]
        assert "SET category_id=NULL" in sqls[3]
        assert "SET merchant='Uber'" in sqls[4]
        assert "account_id=5" in sqls[5] and "deduplication_hash=NULL" in sqls[5]
        assert "counterpart_transaction_id=NULL" in sqls[6] and "IN (1, 9)" in sqls[6]
        session.commit.assert_awaited_once()

    async def test_removing_an_unknown_tag_deletes_nothing(self):
        from app.features.finance.transactions.bulk_edit import BulkWrite
        session = _make_session()
        none_found = MagicMock()
        none_found.all.return_value = []
        session.execute.return_value = none_found
        write = BulkWrite()
        write.remove_tags["nope"] += [1]

        await self._repo(session).apply_bulk_write(write)

        assert session.execute.await_count == 1
        session.commit.assert_awaited_once()


class TestTagAnalyticsQueries:
    @staticmethod
    def _sql(session) -> str:
        return str(session.execute.call_args.args[0].compile(compile_kwargs={"literal_binds": True}))

    async def test_spending_by_tag_groups_by_tag_and_sums_magnitudes(self):
        session = _make_session()
        session.execute.return_value = _rows_all([(1, "travel", 120.5, 3)])
        rows = await TransactionRepository(session).get_spending_by_tag(date(2026, 6, 1), date(2026, 6, 30))
        assert rows == [(1, "travel", Decimal("120.5"), 3)]
        sql = self._sql(session)
        assert "sum(abs(finance.transactions.amount))" in sql.lower()
        assert "GROUP BY tags_1.id, tags_1.name" in sql

    async def test_spending_by_tag_filter_does_not_correlate_to_the_grouped_tag(self):
        """The tag filter's EXISTS must look at every tag of the expense, not only the
        one being grouped: Rome spend inside Travel needs Travel on the same expense."""
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_by_tag(
            date(2026, 6, 1), date(2026, 6, 30), tags=["Travel"]
        )
        sql = self._sql(session)
        tag_filter = sql[sql.rindex("EXISTS (SELECT 1"):]
        assert "FROM finance.tags, finance.transactions_tags" in tag_filter
        assert "lower(finance.tags.name) = 'travel'" in tag_filter
        assert "JOIN finance.tags AS tags_1" in sql

    async def test_global_currency_sums_eur_without_currency_filter(self):
        session = _make_session()
        session.execute.return_value = _rows_all([])
        await TransactionRepository(session).get_spending_by_tag(
            date(2026, 6, 1), date(2026, 6, 30), currency="GLOBAL"
        )
        sql = self._sql(session)
        assert "amount_eur" in sql
        assert "finance.transactions.currency =" not in sql

    async def test_untagged_spending_counts_expenses_without_tags(self):
        session = _make_session()
        session.execute.return_value = _one_result((Decimal("80"), 2))
        total, count = await TransactionRepository(session).get_untagged_spending(date(2026, 6, 1), date(2026, 6, 30))
        assert (total, count) == (Decimal("80"), 2)
        assert "NOT (EXISTS" in self._sql(session)

    async def test_tag_spending_over_time_buckets_only_the_given_tags(self):
        session = _make_session()
        session.execute.return_value = _rows_all([(datetime(2026, 6, 1), 1, 30)])
        rows = await TransactionRepository(session).get_tag_spending_over_time(
            date(2026, 6, 1), date(2026, 6, 30), "month", tag_ids=[1, 2]
        )
        assert rows == [("2026-06", 1, Decimal("30"))]
        sql = self._sql(session)
        assert "date_trunc('month'" in sql
        assert "link.tag_id IN (1, 2)" in sql

    async def test_tag_spending_over_time_without_tags_skips_the_query(self):
        session = _make_session()
        assert await TransactionRepository(session).get_tag_spending_over_time(
            date(2026, 6, 1), date(2026, 6, 30), "month", tag_ids=[]
        ) == []
        session.execute.assert_not_called()

    async def test_tag_pairs_self_joins_each_pair_once(self):
        session = _make_session()
        session.execute.return_value = _rows_all([(1, "travel", 2, "rome", 4, 90)])
        rows = await TransactionRepository(session).get_tag_pairs(date(2026, 6, 1), date(2026, 6, 30), min_count=2)
        assert rows == [(1, "travel", 2, "rome", 4, Decimal("90"))]
        sql = self._sql(session)
        assert "link_a.tag_id < link_b.tag_id" in sql
        assert "HAVING count(finance.transactions.id) >= 2" in sql


def _compiled(session) -> str:
    query = session.execute.call_args.args[0]
    return str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


class TestFindUnmatchedTransaction:
    async def _find(self, session, **kwargs):
        return await TransactionRepository(session).find_unmatched_transaction(
            1, "COMPRA 4681 SAMPLE 4456-901 MATO CONT", Decimal("-100.00"),
            date_from=date(2026, 10, 1), date_to=date(2026, 12, 31), **kwargs,
        )

    async def test_compares_magnitudes_of_purchases_inside_the_window(self):
        # Card expenses are stored positive while the plan's amount is negative.
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        await self._find(session)

        sql = _compiled(session)
        assert "abs(finance.transactions.amount) = 100.00" in sql
        assert "finance.transactions.type = 'expense'" in sql
        assert "finance.transactions.amount < 0" in sql
        assert "2026-10-01" in sql
        assert "2027-01-01" in sql

    async def test_returns_first_candidate_with_the_same_merchant(self):
        other = _make_txn_orm(id=1)
        other.bank_description = "COMPRA 4681 ANOTHER SHOP"
        match = _make_txn_orm(id=2)
        match.bank_description = "COMPRA 4681 SAMPLE 4456901 MATOSINHO"
        session = _make_session()
        session.execute.return_value = _scalar_all([other, match])

        assert await self._find(session) is match

    async def test_excludes_transactions_already_claimed(self):
        session = _make_session()
        session.execute.return_value = _scalar_all([])

        await self._find(session, exclude_ids={7})

        assert "NOT IN (7)" in _compiled(session)


class TestFindOpenPlanMatch:
    async def test_compares_magnitudes_of_plans_opened_near_the_row(self):
        plan = MagicMock(description="COMPRA 4681 SAMPLE 4456-901 MATO CONT")
        session = _make_session()
        session.execute.return_value = _scalar_all([plan])

        found = await TransactionRepository(session).find_open_plan_match(
            1, "COMPRA 4681 SAMPLE 4456901 MATOSINHO", Decimal("100.00"), date(2026, 11, 1), exclude_ids={5},
        )

        assert found is plan
        sql = _compiled(session)
        assert "abs(finance.installment_plans.original_amount) = 100.00" in sql
        assert "2026-10-01" in sql  # row date - 31 days
        assert "2027-01-15" in sql  # row date + 75 days
        assert "NOT IN (5)" in sql
