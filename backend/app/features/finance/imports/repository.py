from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.imports.schemas import (
    ImportBatchFilters,
    ImportRuleCreate,
    ImportRuleFilters,
    ImportRuleUpdate,
)
from app.features.finance.imports.tables import ImportBatch, ImportRule
from app.features.finance.tags.repository import TagRepository
from app.features.finance.tags.tables import FinanceTag


class ImportRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._tag_repo = TagRepository(session)

    async def list_rules(self) -> list[ImportRule]:
        """All rules in match precedence order -- this is what categorization uses,
        so the first rule (lowest position) matching a description wins."""
        result = await self._session.execute(
            select(ImportRule).order_by(ImportRule.position)
        )
        return list(result.scalars().all())

    async def list_rules_page(self, filters: ImportRuleFilters) -> list[ImportRule]:
        query = select(ImportRule)
        if filters.sort == "precedence":
            query = query.order_by(ImportRule.position.asc())
        else:
            query = query.order_by(ImportRule.id.desc())
        if filters.pattern:
            query = query.where(ImportRule.pattern.ilike(f"%{filters.pattern}%"))
        if filters.mode:
            query = query.where(ImportRule.mode == filters.mode)
        if filters.category_id is not None:
            query = query.where(ImportRule.category_id == filters.category_id)
        if filters.account_id is not None:
            query = query.where(ImportRule.account_id == filters.account_id)
        if filters.tag:
            query = query.where(ImportRule.tags.any(func.lower(FinanceTag.name) == filters.tag.strip().lower()))
        query = query.offset(filters.offset).limit(filters.limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def get_rule(self, rule_id: int) -> ImportRule | None:
        result = await self._session.execute(
            select(ImportRule).where(ImportRule.id == rule_id).execution_options(populate_existing=True)
        )
        return result.scalars().first()

    async def get_rules_by_ids(self, rule_ids: list[int]) -> list[ImportRule]:
        result = await self._session.execute(
            select(ImportRule).where(ImportRule.id.in_(rule_ids))
        )
        return list(result.scalars().all())

    async def next_position(self) -> int:
        """Position for a newly created rule: appended after every existing rule, so it
        starts out as the lowest-precedence match until someone reorders it."""
        result = await self._session.execute(select(func.max(ImportRule.position)))
        current_max = result.scalar()
        return 0 if current_max is None else current_max + 1

    async def create_rule(self, data: ImportRuleCreate) -> ImportRule:
        rule = ImportRule(**data.model_dump(exclude={"tag_names"}))
        rule.tags = await self._tag_repo.resolve_tags(data.tag_names)
        rule.position = await self.next_position()
        self._session.add(rule)
        await self._session.commit()
        return await self.get_rule(rule.id)

    async def update_rule(self, rule: ImportRule, data: ImportRuleUpdate) -> ImportRule:
        """Apply the set fields to an already-loaded rule (the service checks the merged conditions first)."""
        changes = data.model_dump(exclude_unset=True)
        tag_names = changes.pop("tag_names", None)
        for field, value in changes.items():
            setattr(rule, field, value)
        if tag_names is not None:
            rule.tags = await self._tag_repo.resolve_tags(tag_names)
        await self._session.commit()
        return await self.get_rule(rule.id)

    async def delete_rules_by_installment_plan(self, installment_plan_id: int) -> int:
        result = await self._session.execute(
            select(ImportRule).where(ImportRule.installment_plan_id == installment_plan_id)
        )
        rules = list(result.scalars().all())
        for rule in rules:
            await self._session.delete(rule)
        if rules:
            await self._session.commit()
        return len(rules)

    async def delete_rule(self, rule_id: int) -> bool:
        result = await self._session.execute(
            select(ImportRule).where(ImportRule.id == rule_id)
        )
        rule = result.scalars().first()
        if rule is None:
            return False
        await self._session.delete(rule)
        await self._session.commit()
        return True

    async def get_batch(self, batch_id: int) -> ImportBatch | None:
        result = await self._session.execute(
            select(ImportBatch).where(ImportBatch.id == batch_id)
        )
        return result.scalars().first()

    async def get_latest_closing_balance_batch(self, account_id: int) -> ImportBatch | None:
        """The batch whose statement ends latest among those that reported the account's
        own closing balance -- the anchor for balance sync (a re-imported older statement
        never wins, whatever its id)."""
        result = await self._session.execute(
            select(ImportBatch)
            .where(
                ImportBatch.account_id == account_id,
                ImportBatch.closing_balance.is_not(None),
                ImportBatch.period_end.is_not(None),
            )
            .order_by(ImportBatch.period_end.desc(), ImportBatch.id.desc())
            .limit(1)
        )
        return result.scalars().first()

    async def list_account_providers(self, account_id: int) -> list[str]:
        result = await self._session.execute(
            select(ImportBatch.provider).where(ImportBatch.account_id == account_id).distinct()
        )
        return list(result.scalars().all())

    async def list_batches(self, filters: ImportBatchFilters) -> list[ImportBatch]:
        result = await self._session.execute(
            select(ImportBatch)
            .order_by(ImportBatch.created_at.desc())
            .offset(filters.offset)
            .limit(filters.limit)
        )
        return list(result.scalars().all())

    async def add_batch(self, batch: ImportBatch) -> ImportBatch:
        """Add batch to session without committing. Caller is responsible for commit."""
        self._session.add(batch)
        await self._session.flush()
        return batch

    def add_rule(self, rule: ImportRule) -> ImportRule:
        """Add rule to session without committing. Caller is responsible for commit."""
        self._session.add(rule)
        return rule

    async def delete_batch(self, batch_id: int) -> bool:
        batch = await self.get_batch(batch_id)
        if batch is None:
            return False
        await self._session.delete(batch)
        await self._session.commit()
        return True

    async def commit(self) -> None:
        await self._session.commit()
