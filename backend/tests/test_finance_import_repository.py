from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.imports.repository import ImportRepository
from app.features.finance.imports.schemas import ImportRuleCreate, ImportRuleFilters, ImportRuleUpdate
from app.features.finance.imports.tables import ImportBatch, ImportRule
from app.features.finance.tags.tables import FinanceTag


class TestGetLatestClosingBalanceBatch:
    @pytest.mark.asyncio
    async def test_returns_the_first_row_of_the_ordered_query(self):
        session = AsyncMock(spec=AsyncSession)
        batch = ImportBatch(closing_balance=Decimal("-10.00"))
        result = MagicMock()
        result.scalars.return_value.first.return_value = batch
        session.execute.return_value = result

        found = await ImportRepository(session).get_latest_closing_balance_batch(5)

        assert found is batch

    @pytest.mark.asyncio
    async def test_query_requires_a_closing_balance_and_period_end_and_sorts_newest_period_first(self):
        session = AsyncMock(spec=AsyncSession)
        result = MagicMock()
        result.scalars.return_value.first.return_value = None
        session.execute.return_value = result

        await ImportRepository(session).get_latest_closing_balance_batch(5)

        sql = str(session.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
        assert "closing_balance IS NOT NULL" in sql
        assert "period_end IS NOT NULL" in sql
        assert "ORDER BY finance.import_batches.period_end DESC, finance.import_batches.id DESC" in sql


def _session_returning(rule=None):
    session = AsyncMock(spec=AsyncSession)
    session.add = MagicMock()
    result = MagicMock()
    result.scalars.return_value.first.return_value = rule
    result.scalars.return_value.all.return_value = []
    result.scalar.return_value = 4
    session.execute.return_value = result
    return session


class TestRuleTags:
    @pytest.mark.asyncio
    async def test_create_resolves_tags_and_appends_the_rule(self):
        session = _session_returning()
        repo = ImportRepository(session)
        travel = FinanceTag(name="travel")
        repo._tag_repo = AsyncMock()
        repo._tag_repo.resolve_tags.return_value = [travel]

        await repo.create_rule(ImportRuleCreate(account_id=3, tag_names=["Travel"]))

        repo._tag_repo.resolve_tags.assert_awaited_once_with(["travel"])
        rule = session.add.call_args.args[0]
        assert rule.tags == [travel]
        assert rule.account_id == 3
        assert rule.position == 5

    @pytest.mark.asyncio
    async def test_update_replaces_tags_only_when_sent(self):
        rule = ImportRule(pattern="UBER")
        rule.tags = [FinanceTag(name="work")]
        session = _session_returning(rule)
        repo = ImportRepository(session)
        repo._tag_repo = AsyncMock()

        await repo.update_rule(rule, ImportRuleUpdate(direction="expense"))

        repo._tag_repo.resolve_tags.assert_not_awaited()
        assert rule.direction == "expense"
        assert [t.name for t in rule.tags] == ["work"]

    @pytest.mark.asyncio
    async def test_update_with_empty_tag_list_clears_them(self):
        rule = ImportRule(pattern="UBER")
        rule.tags = [FinanceTag(name="work")]
        repo = ImportRepository(_session_returning(rule))
        repo._tag_repo = AsyncMock()
        repo._tag_repo.resolve_tags.return_value = []

        await repo.update_rule(rule, ImportRuleUpdate(tag_names=[]))

        assert rule.tags == []

    @pytest.mark.asyncio
    async def test_page_filters_by_tag_and_account(self):
        session = _session_returning()

        await ImportRepository(session).list_rules_page(ImportRuleFilters(tag=" Travel ", account_id=3))

        query = session.execute.await_args.args[0]
        sql = str(query.compile(dialect=postgresql.dialect()))
        assert "finance.import_rules.account_id = %(account_id_1)s" in sql
        assert "EXISTS (SELECT 1" in sql
        assert "finance.import_rules_tags" in sql
        assert "lower(finance.tags.name) = %(lower_1)s" in sql
        assert query.compile().params["lower_1"] == "travel"
