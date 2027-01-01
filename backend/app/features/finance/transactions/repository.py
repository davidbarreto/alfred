from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from sqlalchemy import and_, case, delete, false, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased, selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.installment_plans.tables import InstallmentPlan
from app.features.finance.tags.repository import TagRepository
from app.features.finance.tags.tables import FinanceTag, transactions_tags
from app.features.finance.transactions.tables import Transaction
from app.features.finance.transactions.schemas import (
    GLOBAL_CURRENCY,
    is_all_time,
    TransactionCreate,
    TransactionQuery,
    TransactionUpdate,
    TransactionFilters,
)

from app.shared.utils.statement_text import same_merchant

if TYPE_CHECKING:
    from app.features.finance.transactions.bulk_edit import BulkWrite

_PLACEHOLDER_NOTE_PREFIX = "Placeholder"
_TXN_EXCLUDE = {"tags", "trip_tags"}
# How long before a plan's first installment its purchase can have been made: up to a
# statement cycle plus the payment term, with slack.
PURCHASE_TO_FIRST_INSTALLMENT_DAYS = 75
# A plan's opened_date is the start of the statement that opened it, so the purchase
# can be up to a month after it.
PLAN_OPENED_BEFORE_PURCHASE_DAYS = 31


def _amount_column(currency: str):
    return Transaction.amount_eur if currency == GLOBAL_CURRENCY else Transaction.amount


def _spend_amount(currency: str, transaction_type: str = "expense"):
    """Column to sum for spend reports. Unmatched outgoing transfers count as spend
    (see _spend_condition) but are stored negative, while expenses are stored as
    positive magnitudes -- summing the raw column would let transfers cancel
    expenses, so spend is always the magnitude. Income is summed as stored.
    """
    column = _amount_column(currency)
    return func.abs(column) if transaction_type == "expense" else column


def _signed_eur(amount: Decimal, amount_eur: Decimal | None) -> Decimal | None:
    """Normalizes amount_eur to carry the same sign as `amount`. FX conversion
    (amount / a positive rate) already derives amount_eur from amount so the two
    naturally agree, but a caller building amount_eur some other way (e.g. reusing
    a sibling row's) could pass a mismatched pair -- this is the single choke point
    every write goes through, so it's the cheapest place to guarantee the invariant
    rather than trusting every call site to get it right.
    """
    if amount_eur is None:
        return None
    magnitude = abs(amount_eur)
    return -magnitude if amount < 0 else magnitude


def _confirmed_installment_transfer_condition():
    """True when a row belongs to an installment plan whose zeroed anchor row (see
    create_placeholder_for_plan / the superseded-original path in
    ImportService._apply_one_installment_plan_action) has itself been confirmed as a
    transfer (counterpart_transaction_id set via TransactionService.link_transfer).
    A confirmed anchor means the whole purchase was a transfer to/from another
    Alfred-tracked account, not real spend or an unresolved transfer -- so every
    installment capture in the plan shares that status too, even though each one
    is its own real, non-zero row with no counterpart of its own.
    """
    Anchor = aliased(Transaction)
    installment_plan_transfer_confirmed = (
        select(Anchor.id)
        .where(
            Anchor.installment_plan_id == Transaction.installment_plan_id,
            Anchor.amount == 0,
            Anchor.counterpart_transaction_id.isnot(None),
        )
        .correlate(Transaction)
        .exists()
    )
    return and_(
        Transaction.installment_plan_id.isnot(None),
        installment_plan_transfer_confirmed,
    )


def _spend_condition(transaction_type: str):
    """A transfer with no *confirmed* counterpart transaction is money that left an
    Alfred-tracked account with no verified evidence it landed in another one (e.g.
    sent to an external wallet, converted to a currency Alfred doesn't track, or only
    a rule/user guess at the destination account that was never confirmed) -- it's
    effectively spent, even though the bank/import labeled it a transfer. A transfer
    only stays excluded from spend once counterpart_transaction_id is set (see
    TransactionService.link_transfer) -- counterpart_account_id alone is not proof,
    since it can be an unconfirmed guess. Only applies when reporting "expense"; other
    types (income) match the column exactly.

    Only a negative amount can count as spend -- a positive-amount unmatched transfer
    (e.g. a Revolut top-up funded from an external card) is money coming in, never an
    outflow, regardless of counterpart state.

    An auto-generated mirror row (Transaction.source == "auto_transfer", see
    Account.auto_mirror_transfers) always has its own counterpart_transaction_id set
    (pointing back at the source leg that spawned it) -- excluded from spend by the
    same counterpart_transaction_id check, no separate condition needed.

    A plan's monthly installment captures (type="expense", installment_plan_id set)
    are excluded the same way once their plan's anchor is a confirmed transfer -- see
    _confirmed_installment_transfer_condition.
    """
    if transaction_type == "expense":
        return and_(
            or_(
                Transaction.type == "expense",
                and_(
                    Transaction.type == "transfer",
                    Transaction.counterpart_transaction_id.is_(None),
                    Transaction.amount < 0,
                ),
            ),
            ~_confirmed_installment_transfer_condition(),
        )
    return Transaction.type == transaction_type


_NAME_COLUMN = func.coalesce(Transaction.description, Transaction.merchant, Transaction.bank_description)

_SORT_COLUMNS = {
    "date": Transaction.date,
    "amount": Transaction.amount,
    "name": _NAME_COLUMN,
}


def _build_order_by(sort: str):
    column_key, _, direction = sort.rpartition("_")
    column = _SORT_COLUMNS.get(column_key, Transaction.date)
    return column.asc() if direction == "asc" else column.desc()


def _tag_conditions(tags: list[str] | None, tags_mode: str = "all") -> list:
    """WHERE conditions restricting transactions by the given tags.

    "any" is OR (at least one of the tags); "none" is its negation (none of the tags,
    untagged transactions included); anything else is AND -- a separate .any() per
    tag name, so a transaction must carry every tag (e.g. Travel AND Barcelona).
    Names compare case-insensitively.
    """
    if not tags:
        return []
    if tags_mode in ("any", "none"):
        carries_any = Transaction.tags.any(func.lower(FinanceTag.name).in_([t.lower() for t in tags]))
        return [~carries_any if tags_mode == "none" else carries_any]
    return [Transaction.tags.any(func.lower(FinanceTag.name) == name.lower()) for name in tags]


def _spend_scope(
    from_date: date,
    to_date: date,
    account_id: int | None,
    currency: str,
    tags: list[str] | None = None,
    tags_mode: str = "all",
) -> list:
    """WHERE conditions for the expenses a spend aggregate counts in a range."""
    conditions = [_spend_condition("expense"), Transaction.date >= from_date, Transaction.date <= to_date]
    if currency != GLOBAL_CURRENCY:
        conditions.append(Transaction.currency == currency)
    if account_id is not None:
        conditions.append(Transaction.account_id == account_id)
    conditions.extend(_tag_conditions(tags, tags_mode))
    return conditions


def _filter_conditions(filters: Any, cycle_start_day: int = 1) -> list:
    """Shared WHERE-clause building for anything shaped like TransactionFilters
    (duck-typed: also used by TransactionQuery, the same filters as a request body
    for bulk edits).
    """
    conditions = []
    if filters.type is not None:
        conditions.append(_spend_condition(filters.type))
    if getattr(filters, "uncategorized", False):
        conditions.append(Transaction.category_id.is_(None))
    elif filters.category_id is not None:
        conditions.append(Transaction.category_id == filters.category_id)
    if getattr(filters, "account_id", None) is not None:
        conditions.append(Transaction.account_id == filters.account_id)
    if getattr(filters, "installment_plan_id", None) is not None:
        conditions.append(Transaction.installment_plan_id == filters.installment_plan_id)
    if getattr(filters, "unconfirmed_transfer", False):
        conditions.append(
            and_(
                Transaction.type == "transfer",
                Transaction.counterpart_transaction_id.is_(None),
                ~_confirmed_installment_transfer_condition(),
            )
        )
    if filters.merchant is not None:
        conditions.append(Transaction.merchant.ilike(f"%{filters.merchant}%"))
    conditions.extend(_tag_conditions(getattr(filters, "tags", None), getattr(filters, "tags_mode", "all")))
    if getattr(filters, "search", None):
        pattern = f"%{filters.search}%"
        conditions.append(
            or_(
                Transaction.description.ilike(pattern),
                Transaction.merchant.ilike(pattern),
                Transaction.bank_description.ilike(pattern),
            )
        )
    if filters.currency is not None and filters.currency != GLOBAL_CURRENCY:
        conditions.append(Transaction.currency == filters.currency)
    min_amount = getattr(filters, "min_amount", None)
    max_amount = getattr(filters, "max_amount", None)
    if min_amount is not None or max_amount is not None:
        abs_amount = func.abs(_amount_column(filters.currency or GLOBAL_CURRENCY))
        if min_amount is not None:
            conditions.append(abs_amount >= min_amount)
        if max_amount is not None:
            conditions.append(abs_amount <= max_amount)
    if filters.from_date is not None:
        conditions.append(Transaction.date >= filters.from_date)
    if filters.to_date is not None:
        conditions.append(Transaction.date <= filters.to_date)
    elif filters.period is not None and not is_all_time(filters.period):
        from app.features.finance.transactions.schemas import resolve_period
        from_dt, to_dt = resolve_period(filters.period, filters.from_date, filters.to_date, cycle_start_day)
        conditions.append(Transaction.date >= from_dt)
        conditions.append(Transaction.date <= to_dt)
    return conditions


class TransactionRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._tag_repo = TagRepository(session)

    async def get(self, transaction_id: int) -> Transaction | None:
        result = await self._session.execute(
            select(Transaction)
            .options(selectinload(Transaction.tags))
            .where(Transaction.id == transaction_id)
        )
        return result.scalars().first()

    async def get_related(self, transaction: Transaction) -> Transaction | None:
        """The confirmed transfer counterpart, if any -- two cheap PK lookups rather
        than a join, since this is an on-demand single-row fetch, not a list-rendering
        hot path. Returns None both when there's no counterpart and when the FK is
        dangling (e.g. the counterpart was deleted), so callers don't need to
        special-case either.
        """
        if transaction.counterpart_transaction_id is None:
            return None
        return await self.get(transaction.counterpart_transaction_id)

    async def get_transfer_match_candidates(self, transaction: Transaction) -> list[Transaction]:
        """Other accounts' unmatched legs that could be this transaction's missing
        counterpart, same day only, not a mirror row. A candidate's counterpart_account_id
        may be set from an import rule's guessed destination account rather than a
        confirmed link (see TransactionService.link_transfer) -- that's not disqualifying
        as long as the guess already points back at this transaction's own account, since
        that's consistent with this transaction being the missing counterpart. A guess
        pointing at some other account rules the candidate out, narrowing results instead
        of blocking the search entirely. Used to reconcile a transfer whose two legs were
        imported from separate statement files (or, for a same-file currency exchange,
        never paired at import time), so no shared transfer_pair_key was ever set. Not
        restricted to type=transfer -- one or both legs may have been miscategorized as
        expense/income on import, which is exactly the case this is meant to catch.
        Candidates are only ever suggested, never auto-linked. Two independent match
        strategies, either sufficient:
        - same currency + exactly opposite amount -- a same-currency transfer split
          across separate imports (e.g. an external card charge and the Revolut top-up
          it funds).
        - opposite sign, different currency, EUR-normalized magnitudes within 5% of
          each other -- a cross-currency transfer (e.g. a Wise EUR debit funding a
          Banco Inter BRL credit) or a same-bank currency exchange. Deliberately does
          not require bank_description to match: two different institutions describe
          the same transfer in unrelated, independently-generated text (a counterparty
          name on one side, bank jargon on the other), so requiring equality there
          made this strategy unreachable for the exact cross-currency transfers it's
          meant to catch. The 5% tolerance is generous enough to absorb a bank's
          exchange spread while still ruling out an unrelated same-day transfer.
          When amount_eur isn't available on one of the legs (no FX rate on record),
          falls back to requiring identical bank_description, since without an
          EUR-normalized amount to compare there'd otherwise be nothing to narrow the
          match down beyond "opposite sign, different currency, same day".

        A candidate anchoring an installment plan (its own amount zeroed to 0.00 --
        see create_placeholder_for_plan, and the superseded-original path in
        ImportService._apply_one_installment_plan_action) can never satisfy either
        strategy on its raw amount/date: the real value only exists on
        InstallmentPlan.original_amount, and its date is the plan's opened_date (an
        import period boundary, not the actual purchase day -- e.g. a Revolut top-up
        paid via an ActivoBank card and then split into installments never has a
        -100 row to match against, only 0.00). For such a candidate, the
        same-currency amount check, the cross-currency amount_eur check, and the day
        check all substitute the plan's original_amount/opened_date (matched by
        month, not exact day) for the candidate's own zeroed amount/date --
        original_amount doubles as the EUR-normalized amount since a plan anchor is
        always created in EUR (see create_placeholder_for_plan). `transaction` itself
        may just as well be a plan anchor (the user opened the placeholder row and
        asked to find its match) -- substituted the same way before building the
        query.
        """
        transaction_amount = transaction.amount
        transaction_amount_eur = transaction.amount_eur
        transaction_date = transaction.date
        transaction_is_plan_anchor = False
        if transaction.installment_plan_id is not None and transaction.amount == 0:
            plan_result = await self._session.execute(
                select(InstallmentPlan).where(InstallmentPlan.id == transaction.installment_plan_id)
            )
            transaction_plan = plan_result.scalars().first()
            if transaction_plan is not None and transaction_plan.original_amount is not None:
                transaction_amount = transaction_plan.original_amount
                transaction_amount_eur = transaction_plan.original_amount
                transaction_date = datetime.combine(transaction_plan.opened_date, datetime.min.time())
                transaction_is_plan_anchor = True

        plan_anchor = and_(
            Transaction.installment_plan_id.isnot(None),
            Transaction.amount == 0,
            InstallmentPlan.original_amount.isnot(None),
        )
        effective_amount = case((plan_anchor, InstallmentPlan.original_amount), else_=Transaction.amount)
        effective_amount_eur = case((plan_anchor, InstallmentPlan.original_amount), else_=Transaction.amount_eur)
        same_currency_opposite_amount = and_(
            Transaction.currency == transaction.currency,
            effective_amount == -transaction_amount,
        )
        cross_currency_opposite_sign = and_(
            Transaction.currency != transaction.currency,
            Transaction.amount < 0 if transaction_amount > 0 else Transaction.amount > 0,
        )
        if transaction_amount_eur is not None:
            cross_currency_opposite_sign = and_(
                cross_currency_opposite_sign,
                effective_amount_eur.isnot(None),
                func.abs(func.abs(effective_amount_eur) - abs(transaction_amount_eur))
                <= abs(transaction_amount_eur) * Decimal("0.05"),
            )
        else:
            cross_currency_opposite_sign = and_(
                cross_currency_opposite_sign,
                Transaction.bank_description.isnot(None),
                Transaction.bank_description == transaction.bank_description,
            )
        same_month_as_plan_open = and_(
            plan_anchor,
            func.extract("year", InstallmentPlan.opened_date) == transaction_date.year,
            func.extract("month", InstallmentPlan.opened_date) == transaction_date.month,
        )
        if transaction_is_plan_anchor:
            date_matches = or_(
                and_(
                    func.extract("year", Transaction.date) == transaction_date.year,
                    func.extract("month", Transaction.date) == transaction_date.month,
                ),
                same_month_as_plan_open,
            )
        else:
            date_matches = or_(func.date(Transaction.date) == func.date(transaction_date), same_month_as_plan_open)
        result = await self._session.execute(
            select(Transaction)
            .outerjoin(InstallmentPlan, Transaction.installment_plan_id == InstallmentPlan.id)
            .where(
                Transaction.id != transaction.id,
                Transaction.account_id != transaction.account_id,
                or_(
                    Transaction.counterpart_account_id.is_(None),
                    Transaction.counterpart_account_id == transaction.account_id,
                ),
                Transaction.counterpart_transaction_id.is_(None),
                date_matches,
                or_(same_currency_opposite_amount, cross_currency_opposite_sign),
            )
        )
        return list(result.scalars().all())

    async def set_counterpart_transaction(self, transaction_id: int, counterpart_transaction_id: int | None) -> None:
        """Raw column update, no ORM object refresh -- used to confirm a link (or clear
        one) without re-triggering balance/mirror side effects, which the caller has
        already applied (or never needed) separately.
        """
        await self._session.execute(
            update(Transaction)
            .where(Transaction.id == transaction_id)
            .values(counterpart_transaction_id=counterpart_transaction_id)
        )
        await self._session.commit()

    async def list(self, filters: TransactionFilters, cycle_start_day: int = 1) -> list[Transaction]:
        query = select(Transaction).options(selectinload(Transaction.tags)).order_by(_build_order_by(filters.sort))
        for condition in _filter_conditions(filters, cycle_start_day):
            query = query.where(condition)
        query = query.offset(filters.offset).limit(filters.limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def get_filtered_sum(self, filters: TransactionFilters, cycle_start_day: int = 1) -> tuple[Decimal, int]:
        """Net signed total across every transaction matching filters.type (and the
        rest of the filter set), regardless of pagination -- expense debits (stored
        as an unsigned magnitude); income and transfer both already store their real
        signed delta directly, so they're summed as-is, matching the sign convention
        used everywhere else (_account_delta, get_ledger_events). Used for the "total
        across all pages of this filtered result" summary on the transactions page.
        """
        # No currency filter means the list itself spans every currency, so the sum
        # must be normalized (amount_eur) rather than adding raw native amounts
        # across currencies -- same fallback GLOBAL_CURRENCY uses everywhere else.
        amount_column = _amount_column(filters.currency or GLOBAL_CURRENCY)
        delta = case((Transaction.type == "expense", -amount_column), else_=amount_column)
        query = select(func.coalesce(func.sum(delta), 0), func.count(Transaction.id))
        for condition in _filter_conditions(filters, cycle_start_day):
            query = query.where(condition)
        result = await self._session.execute(query)
        total, count = result.one()
        return Decimal(str(total)), count

    async def sum_account_delta_from(self, account_id: int, from_date: date) -> Decimal:
        """Net signed effect on one account of every transaction dated on/after from_date
        (same sign convention as get_filtered_sum). Used to roll an account forward from a
        statement's closing balance."""
        delta = case((Transaction.type == "expense", -Transaction.amount), else_=Transaction.amount)
        result = await self._session.execute(
            select(func.coalesce(func.sum(delta), 0)).where(
                Transaction.account_id == account_id,
                Transaction.date >= datetime.combine(from_date, time.min),
            )
        )
        return Decimal(str(result.scalar_one()))

    async def get_filtered_sum_by_currency(
        self, filters: TransactionFilters, cycle_start_day: int = 1
    ) -> list[tuple[str, Decimal, int]]:
        """Per-currency net signed totals across every transaction matching filters,
        using each row's native amount (not amount_eur) -- lets the transactions page
        show a currency breakdown alongside the EUR-normalized total when the
        filtered result spans more than one currency. Only meaningful when
        filters.currency is unset (see TransactionService.filtered_sum); with a
        currency filter applied there is only ever one group.
        """
        delta = case((Transaction.type == "expense", -Transaction.amount), else_=Transaction.amount)
        query = select(Transaction.currency, func.coalesce(func.sum(delta), 0), func.count(Transaction.id))
        for condition in _filter_conditions(filters, cycle_start_day):
            query = query.where(condition)
        query = query.group_by(Transaction.currency)
        result = await self._session.execute(query)
        return [(currency, Decimal(str(total)), count) for currency, total, count in result.all()]

    async def get_many(self, transaction_ids: list[int]) -> list[Transaction]:
        """The given transactions with their tags; ids that do not exist are left out."""
        result = await self._session.execute(
            select(Transaction).options(selectinload(Transaction.tags)).where(Transaction.id.in_(transaction_ids))
        )
        return list(result.scalars().all())

    async def list_matching(
        self, filters: TransactionQuery, cycle_start_day: int = 1, limit: int | None = None
    ) -> list[Transaction]:
        """Every transaction matching filters (no paging), newest first, with tags."""
        query = select(Transaction).options(selectinload(Transaction.tags)).order_by(_build_order_by("date_desc"))
        for condition in _filter_conditions(filters, cycle_start_day):
            query = query.where(condition)
        if limit is not None:
            query = query.limit(limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def get_auto_transfer_ids(self, transaction_ids: list[int]) -> set[int]:
        """Which of the given transactions are auto-generated transfer mirrors."""
        if not transaction_ids:
            return set()
        result = await self._session.execute(
            select(Transaction.id).where(Transaction.id.in_(transaction_ids), Transaction.source == "auto_transfer")
        )
        return set(result.scalars().all())

    async def apply_bulk_write(self, write: BulkWrite) -> None:
        """Make every write of a bulk edit in one commit. Moved rows lose their
        deduplication_hash: it was computed against the old account (and the source
        statement's balance, which isn't stored), so it can no longer detect a re-import.
        Account balances are adjusted by the caller (AccountRepository.adjust_balance)."""
        if write.add_tags:
            tags = await self._tag_repo.resolve_tags(list(write.add_tags))
            await self._session.flush()
            tag_ids = {tag.name.lower(): tag.id for tag in tags}
            links = [
                {"transaction_id": transaction_id, "tag_id": tag_ids[name]}
                for name, transaction_ids in write.add_tags.items()
                for transaction_id in transaction_ids
            ]
            await self._session.execute(pg_insert(transactions_tags).values(links).on_conflict_do_nothing())
        if write.remove_tags:
            result = await self._session.execute(
                select(FinanceTag.id, func.lower(FinanceTag.name)).where(
                    func.lower(FinanceTag.name).in_(list(write.remove_tags))
                )
            )
            for tag_id, name in result.all():
                await self._session.execute(
                    delete(transactions_tags).where(
                        transactions_tags.c.tag_id == tag_id,
                        transactions_tags.c.transaction_id.in_(write.remove_tags[name]),
                    )
                )
        for category_id, transaction_ids in write.categories.items():
            await self._session.execute(
                update(Transaction).where(Transaction.id.in_(transaction_ids)).values(category_id=category_id)
            )
        for merchant, transaction_ids in write.merchants.items():
            await self._session.execute(
                update(Transaction).where(Transaction.id.in_(transaction_ids)).values(merchant=merchant)
            )
        for account_id, transaction_ids in write.accounts.items():
            await self._session.execute(
                update(Transaction)
                .where(Transaction.id.in_(transaction_ids))
                .values(account_id=account_id, deduplication_hash=None)
            )
        if write.unlink_ids:
            await self._session.execute(
                update(Transaction)
                .where(Transaction.id.in_(list(write.unlink_ids)))
                .values(counterpart_transaction_id=None)
            )
        await self._session.commit()

    async def create(self, data: TransactionCreate, amount_eur: Decimal | None = None) -> Transaction:
        transaction = Transaction(
            **data.model_dump(exclude=_TXN_EXCLUDE), amount_eur=_signed_eur(data.amount, amount_eur)
        )
        transaction.tags = await self._tag_repo.resolve_tags(data.tags)
        self._session.add(transaction)
        await self._session.commit()
        result = await self._session.execute(
            select(Transaction).options(selectinload(Transaction.tags)).where(Transaction.id == transaction.id)
        )
        return result.scalars().one()

    async def update(
        self,
        transaction_id: int,
        data: TransactionUpdate,
        amount_eur: Decimal | None = None,
        recompute_amount_eur: bool = False,
    ) -> Transaction | None:
        transaction = await self.get(transaction_id)
        if transaction is None:
            return None
        update_data = data.model_dump(exclude_unset=True)
        if "tags" in update_data:
            transaction.tags = await self._tag_repo.resolve_tags(update_data.pop("tags"))
        for field, value in update_data.items():
            setattr(transaction, field, value)
        if recompute_amount_eur:
            transaction.amount_eur = _signed_eur(transaction.amount, amount_eur)
        await self._session.commit()
        result = await self._session.execute(
            select(Transaction).options(selectinload(Transaction.tags)).where(Transaction.id == transaction_id)
        )
        return result.scalars().one()

    async def add(self, data: TransactionCreate, amount_eur: Decimal | None = None) -> Transaction:
        """Add transaction to session without committing. Caller is responsible for commit."""
        transaction = Transaction(
            **data.model_dump(exclude=_TXN_EXCLUDE), amount_eur=_signed_eur(data.amount, amount_eur)
        )
        transaction.tags = await self._tag_repo.resolve_tags(data.tags)
        self._session.add(transaction)
        return transaction

    async def count_by_account(self, account_id: int) -> int:
        result = await self._session.execute(
            select(func.count(Transaction.id)).where(Transaction.account_id == account_id)
        )
        return result.scalar_one()

    async def exists_by_dedup_hash(self, dedup_hash: str) -> bool:
        result = await self._session.execute(
            select(Transaction.id).where(Transaction.deduplication_hash == dedup_hash)
        )
        return result.scalar() is not None

    async def get_by_dedup_hash(self, dedup_hash: str) -> Transaction | None:
        result = await self._session.execute(
            select(Transaction).where(Transaction.deduplication_hash == dedup_hash)
        )
        return result.scalars().first()

    async def get_existing_dedup_hashes(self, dedup_hashes: list[str]) -> set[str]:
        if not dedup_hashes:
            return set()
        result = await self._session.execute(
            select(Transaction.deduplication_hash).where(
                Transaction.deduplication_hash.in_(dedup_hashes)
            )
        )
        return {row for row in result.scalars().all()}

    async def get_existing_keys(
        self, account_id: int, dates: set[date]
    ) -> set[tuple[date, str, Decimal]]:
        """Every (date, bank_description, amount) already stored for this account on
        the given dates -- used to flag statement-format imports with no reported
        balance (so no reliable per-row disambiguator) as duplicates by content, since
        a synthetic per-file occurrence counter can't stay reproducible across separate
        import runs that don't repeat rows in the same relative order.
        """
        if not dates:
            return set()
        result = await self._session.execute(
            select(Transaction.date, Transaction.bank_description, Transaction.amount).where(
                Transaction.account_id == account_id,
                func.date(Transaction.date).in_(dates),
            )
        )
        return {(row[0].date(), row[1], row[2]) for row in result.all()}

    async def find_near_amount(
        self, account_id: int, amounts: set[Decimal], start: date, end: date
    ) -> list[tuple[int, date, str, Decimal]]:
        """(id, day, label, absolute amount) of every transaction on this account dated start..end (inclusive)
        whose absolute amount is in ``amounts`` -- the candidates for an import row that may be the same charge
        re-reported with another date. The label is the merchant, else the description, else the bank text."""
        if not amounts:
            return []
        result = await self._session.execute(
            select(
                Transaction.id,
                Transaction.date,
                func.coalesce(Transaction.merchant, Transaction.description, Transaction.bank_description, ""),
                func.abs(Transaction.amount),
            ).where(
                Transaction.account_id == account_id,
                func.abs(Transaction.amount).in_(amounts),
                func.date(Transaction.date) >= start,
                func.date(Transaction.date) <= end,
            )
        )
        return [(row[0], row[1].date(), row[2], row[3]) for row in result.all()]

    async def find_unlinked_by_key(
        self, account_id: int, day: date, bank_description: str, amount: Decimal
    ) -> Transaction | None:
        """An existing transaction with this (date, bank_description, amount) that isn't
        linked to an installment plan -- the target of an import row that duplicates it."""
        result = await self._session.execute(
            select(Transaction)
            .where(
                Transaction.account_id == account_id,
                func.date(Transaction.date) == day,
                Transaction.bank_description == bank_description,
                Transaction.amount == amount,
                Transaction.installment_plan_id.is_(None),
            )
            .order_by(Transaction.id)
            .limit(1)
        )
        return result.scalars().first()

    async def link_to_installment_plan(self, transaction_id: int, plan_id: int, account_id: int) -> bool:
        """Link a still-unlinked transaction of this account to a plan; False if it is gone,
        belongs to another account or is already linked (so a repeat is a no-op)."""
        transaction = await self.get(transaction_id)
        if (
            transaction is None
            or transaction.account_id != account_id
            or transaction.installment_plan_id is not None
        ):
            return False
        transaction.installment_plan_id = plan_id
        await self._session.commit()
        return True

    async def find_unmatched_transaction(
        self,
        account_id: int,
        bank_description: str,
        amount: Decimal,
        *,
        date_from: date,
        date_to: date,
        exclude_ids: set[int] | None = None,
    ) -> Transaction | None:
        """A pre-existing, not-yet-linked purchase matching (account, merchant,
        amount) between two dates -- used when a plan is first created, to find its
        original lump-sum purchase. Amounts compare by size: a purchase is stored
        positive as an expense and negative as a transfer, whatever sign the
        statement gave the plan. The latest match wins."""
        query = select(Transaction).where(
            Transaction.account_id == account_id,
            func.abs(Transaction.amount) == abs(amount),
            Transaction.amount != 0,
            or_(Transaction.type == "expense", and_(Transaction.type == "transfer", Transaction.amount < 0)),
            Transaction.date >= datetime.combine(date_from, datetime.min.time()),
            Transaction.date < datetime.combine(date_to + timedelta(days=1), datetime.min.time()),
            Transaction.installment_plan_id.is_(None),
        )
        if exclude_ids:
            query = query.where(Transaction.id.notin_(exclude_ids))
        result = await self._session.execute(query.order_by(Transaction.date.desc(), Transaction.id.desc()))
        return next(
            (t for t in result.scalars().all() if same_merchant(t.bank_description or "", bank_description)),
            None,
        )

    async def find_open_plan_match(
        self,
        account_id: int,
        bank_description: str,
        amount: Decimal,
        row_date: date,
        *,
        exclude_ids: set[int] | None = None,
    ) -> InstallmentPlan | None:
        """An open installment plan whose original lump-sum purchase this row could
        be, matched by (account, merchant, amount) for a plan opened around the row's
        date. Skips plans that already have their real original matched (a
        non-placeholder zeroed transaction already linked); a plan with only a
        placeholder, or nothing yet, is still eligible. Runs for every newly-parsed
        row of every import (not just PDF-sourced ones), so a CSV import landing
        before OR after the PDF that created the plan both resolve the same way.
        """
        already_matched = (
            select(Transaction.id)
            .where(
                Transaction.installment_plan_id == InstallmentPlan.id,
                Transaction.amount == 0,
                or_(
                    Transaction.note.is_(None),
                    ~Transaction.note.like(f"{_PLACEHOLDER_NOTE_PREFIX}%"),
                ),
            )
            .correlate(InstallmentPlan)
            .exists()
        )
        query = select(InstallmentPlan).where(
            InstallmentPlan.account_id == account_id,
            InstallmentPlan.status == "open",
            func.abs(InstallmentPlan.original_amount) == abs(amount),
            InstallmentPlan.opened_date >= row_date - timedelta(days=PLAN_OPENED_BEFORE_PURCHASE_DAYS),
            InstallmentPlan.opened_date <= row_date + timedelta(days=PURCHASE_TO_FIRST_INSTALLMENT_DAYS),
            ~already_matched,
        )
        if exclude_ids:
            query = query.where(InstallmentPlan.id.notin_(exclude_ids))
        result = await self._session.execute(query.order_by(InstallmentPlan.opened_date, InstallmentPlan.id))
        return next(
            (p for p in result.scalars().all() if same_merchant(p.description, bank_description)),
            None,
        )

    async def create_placeholder_for_plan(
        self, account_id: int, plan_id: int, description: str, txn_date: date, note: str
    ) -> Transaction:
        """A zeroed anchor transaction for a plan whose original purchase hasn't been
        matched to any imported transaction yet, so the plan always has something to
        show on its transaction list. Deleted automatically once a real match is
        found (see delete_placeholder_for_plan)."""
        placeholder = Transaction(
            account_id=account_id,
            date=datetime.combine(txn_date, datetime.min.time()),
            amount=Decimal("0.00"),
            currency="EUR",
            type="expense",
            description=description,
            note=note,
            installment_plan_id=plan_id,
        )
        self._session.add(placeholder)
        await self._session.commit()
        await self._session.refresh(placeholder)
        return placeholder

    async def delete_placeholder_for_plan(self, plan_id: int) -> None:
        result = await self._session.execute(
            select(Transaction).where(
                Transaction.installment_plan_id == plan_id,
                Transaction.amount == 0,
                Transaction.note.like(f"{_PLACEHOLDER_NOTE_PREFIX}%"),
            )
        )
        placeholder = result.scalars().first()
        if placeholder is not None:
            await self._session.delete(placeholder)
            await self._session.commit()

    async def unlink_installment_plan(self, transaction_id: int) -> Transaction | None:
        """Clear a mismatched link -- the transaction itself is kept, same treatment
        as deleting a whole plan (InstallmentPlanService.delete), just for one row."""
        transaction = await self.get(transaction_id)
        if transaction is None:
            return None
        transaction.installment_plan_id = None
        await self._session.commit()
        await self._session.refresh(transaction)
        return transaction

    async def get_mirror(self, source_transaction_id: int) -> Transaction | None:
        result = await self._session.execute(
            select(Transaction).where(
                Transaction.counterpart_transaction_id == source_transaction_id,
                Transaction.source == "auto_transfer",
            )
        )
        return result.scalars().first()

    async def get_by_ids(self, transaction_ids: list[int]) -> list[Transaction]:
        if not transaction_ids:
            return []
        result = await self._session.execute(
            select(Transaction).where(Transaction.id.in_(transaction_ids))
        )
        return list(result.scalars().all())

    async def get_ids_by_import_batch(self, import_batch_id: int) -> list[int]:
        result = await self._session.execute(
            select(Transaction.id).where(Transaction.import_batch_id == import_batch_id)
        )
        return list(result.scalars().all())

    async def delete_by_ids(self, transaction_ids: list[int]) -> int:
        if not transaction_ids:
            return 0
        result = await self._session.execute(
            select(Transaction).where(Transaction.id.in_(transaction_ids))
        )
        transactions = list(result.scalars().all())
        for transaction in transactions:
            await self._session.delete(transaction)
        await self._session.commit()
        return len(transactions)

    async def delete(self, transaction_id: int) -> bool:
        transaction = await self.get(transaction_id)
        if transaction is None:
            return False
        await self._session.delete(transaction)
        await self._session.commit()
        return True

    async def get_spending_total(
        self,
        from_date: date,
        to_date: date,
        category_id: int | None = None,
        account_id: int | None = None,
        merchant: str | None = None,
        currency: str = "EUR",
        transaction_type: str = "expense",
        tags: list[str] | None = None,
        tags_mode: str = "all",
    ) -> tuple[Decimal, int]:
        amount_column = _spend_amount(currency, transaction_type)
        query = select(
            func.coalesce(func.sum(amount_column), 0),
            func.count(Transaction.id),
        ).where(
            _spend_condition(transaction_type),
            Transaction.date >= from_date,
            Transaction.date <= to_date,
        )
        if currency != GLOBAL_CURRENCY:
            query = query.where(Transaction.currency == currency)
        if category_id is not None:
            query = query.where(Transaction.category_id == category_id)
        if account_id is not None:
            query = query.where(Transaction.account_id == account_id)
        if merchant is not None:
            query = query.where(Transaction.merchant.ilike(f"%{merchant}%"))
        query = query.where(*_tag_conditions(tags, tags_mode))
        result = await self._session.execute(query)
        total, count = result.one()
        return Decimal(str(total)), count

    async def get_top_expenses(
        self,
        from_date: date,
        to_date: date,
        top_n: int,
        category_id: int | None = None,
        currency: str = "EUR",
        tags: list[str] | None = None,
        tags_mode: str = "all",
    ) -> list[Transaction]:
        query = (
            select(Transaction)
            .options(selectinload(Transaction.tags))
            .where(
                _spend_condition("expense"),
                Transaction.date >= from_date,
                Transaction.date <= to_date,
            )
            .order_by(_amount_column(currency).desc())
            .limit(top_n)
        )
        if currency != GLOBAL_CURRENCY:
            query = query.where(Transaction.currency == currency)
        if category_id is not None:
            query = query.where(Transaction.category_id == category_id)
        query = query.where(*_tag_conditions(tags, tags_mode))
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def get_spending_by_category(
        self,
        from_date: date,
        to_date: date,
        account_id: int | None = None,
        currency: str = "EUR",
        tags: list[str] | None = None,
        tags_mode: str = "all",
        exclude_tag_ids: list[int] | None = None,
    ) -> list[tuple[int | None, str | None, Decimal, int]]:
        from app.features.finance.categories.tables import Category

        amount_column = _spend_amount(currency)
        query = (
            select(
                Transaction.category_id,
                Category.name,
                func.coalesce(func.sum(amount_column), 0),
                func.count(Transaction.id),
            )
            .outerjoin(Category, Transaction.category_id == Category.id)
            .where(
                _spend_condition("expense"),
                Transaction.date >= from_date,
                Transaction.date <= to_date,
            )
            .group_by(Transaction.category_id, Category.name)
            .order_by(func.sum(amount_column).desc())
        )
        if currency != GLOBAL_CURRENCY:
            query = query.where(Transaction.currency == currency)
        if account_id is not None:
            query = query.where(Transaction.account_id == account_id)
        query = query.where(*_tag_conditions(tags, tags_mode))
        if exclude_tag_ids:
            # Transactions carrying a budgeted tag count toward that tag's budget, not their category's.
            query = query.where(~Transaction.tags.any(FinanceTag.id.in_(exclude_tag_ids)))
        result = await self._session.execute(query)
        return [
            (row[0], row[1], Decimal(str(row[2])), row[3])
            for row in result.all()
        ]

    async def get_tag_budget_spending(
        self,
        from_date: date,
        to_date: date,
        tag_id: int,
        older_tag_ids: list[int],
        currency: str = "EUR",
    ) -> tuple[Decimal, int]:
        """Spend carrying `tag_id`, plus how many transactions were left out because they
        also carry a tag whose budget is older (those count toward the older budget)."""
        amount_column = _spend_amount(currency)
        has_older_tag = (
            Transaction.tags.any(FinanceTag.id.in_(older_tag_ids)) if older_tag_ids else false()
        )
        query = select(
            func.coalesce(func.sum(amount_column).filter(~has_older_tag), 0),
            func.count(Transaction.id).filter(has_older_tag),
        ).where(
            _spend_condition("expense"),
            Transaction.date >= from_date,
            Transaction.date <= to_date,
            Transaction.tags.any(FinanceTag.id == tag_id),
        )
        if currency != GLOBAL_CURRENCY:
            query = query.where(Transaction.currency == currency)
        total, overlap = (await self._session.execute(query)).one()
        return Decimal(str(total)), overlap

    async def get_spending_over_time(
        self,
        from_date: date,
        to_date: date,
        group_by: str,
        account_id: int | None = None,
        currency: str = "EUR",
        transaction_type: str = "expense",
        tags: list[str] | None = None,
        tags_mode: str = "all",
    ) -> list[tuple[str, Decimal]]:
        """Aggregate expense (or income) totals bucketed by day or month, entirely
        in SQL -- unlike fetching raw transactions, this scales to any date range
        without a row cap silently dropping older buckets.
        """
        amount_column = _spend_amount(currency, transaction_type)
        bucket = func.date_trunc(group_by, Transaction.date)
        query = (
            select(bucket, func.coalesce(func.sum(amount_column), 0))
            .where(
                _spend_condition(transaction_type),
                Transaction.date >= from_date,
                Transaction.date <= to_date,
            )
            .group_by(bucket)
            .order_by(bucket)
        )
        if currency != GLOBAL_CURRENCY:
            query = query.where(Transaction.currency == currency)
        if account_id is not None:
            query = query.where(Transaction.account_id == account_id)
        query = query.where(*_tag_conditions(tags, tags_mode))
        result = await self._session.execute(query)
        key_format = "%Y-%m" if group_by == "month" else "%Y-%m-%d"
        return [(row[0].strftime(key_format), Decimal(str(row[1]))) for row in result.all()]

    async def get_spending_by_tag(
        self,
        from_date: date,
        to_date: date,
        account_id: int | None = None,
        currency: str = "EUR",
        tags: list[str] | None = None,
        tags_mode: str = "all",
    ) -> list[tuple[int, str, Decimal, int]]:
        """Spend per tag, biggest first. An expense with several tags counts once under
        each of them, so the totals overlap. `tags` narrows to expenses carrying those
        tags first (e.g. the other tags found on Travel expenses)."""
        # Aliased so the tag filter's own EXISTS over finance.tags doesn't correlate to these joins.
        link = transactions_tags.alias("link")
        tag = aliased(FinanceTag)
        amount_column = _spend_amount(currency)
        query = (
            select(tag.id, tag.name, func.coalesce(func.sum(amount_column), 0), func.count(Transaction.id))
            .join(link, link.c.transaction_id == Transaction.id)
            .join(tag, tag.id == link.c.tag_id)
            .where(*_spend_scope(from_date, to_date, account_id, currency, tags, tags_mode))
            .group_by(tag.id, tag.name)
            .order_by(func.sum(amount_column).desc(), tag.name)
        )
        result = await self._session.execute(query)
        return [(row[0], row[1], Decimal(str(row[2])), row[3]) for row in result.all()]

    async def get_untagged_spending(
        self,
        from_date: date,
        to_date: date,
        account_id: int | None = None,
        currency: str = "EUR",
    ) -> tuple[Decimal, int]:
        amount_column = _spend_amount(currency)
        query = select(func.coalesce(func.sum(amount_column), 0), func.count(Transaction.id)).where(
            *_spend_scope(from_date, to_date, account_id, currency),
            ~Transaction.tags.any(),
        )
        result = await self._session.execute(query)
        total, count = result.one()
        return Decimal(str(total)), count

    async def get_tag_spending_over_time(
        self,
        from_date: date,
        to_date: date,
        group_by: str,
        tag_ids: list[int],
        account_id: int | None = None,
        currency: str = "EUR",
        tags: list[str] | None = None,
        tags_mode: str = "all",
    ) -> list[tuple[str, int, Decimal]]:
        """(period, tag id, spend) for the given tags, bucketed by day or month."""
        if not tag_ids:
            return []
        link = transactions_tags.alias("link")
        amount_column = _spend_amount(currency)
        bucket = func.date_trunc(group_by, Transaction.date)
        query = (
            select(bucket, link.c.tag_id, func.coalesce(func.sum(amount_column), 0))
            .join(link, link.c.transaction_id == Transaction.id)
            .where(
                *_spend_scope(from_date, to_date, account_id, currency, tags, tags_mode),
                link.c.tag_id.in_(tag_ids),
            )
            .group_by(bucket, link.c.tag_id)
            .order_by(bucket)
        )
        result = await self._session.execute(query)
        key_format = "%Y-%m" if group_by == "month" else "%Y-%m-%d"
        return [(row[0].strftime(key_format), row[1], Decimal(str(row[2]))) for row in result.all()]

    async def get_tag_pairs(
        self,
        from_date: date,
        to_date: date,
        account_id: int | None = None,
        currency: str = "EUR",
        min_count: int = 1,
        tags: list[str] | None = None,
        tags_mode: str = "all",
    ) -> list[tuple[int, str, int, str, int, Decimal]]:
        """Pairs of tags found together on the same expenses: (tag id, name, other tag id,
        name, shared expenses, their spend), most shared first. Each pair once (lower id first)."""
        link_a = transactions_tags.alias("link_a")
        link_b = transactions_tags.alias("link_b")
        tag_a = aliased(FinanceTag)
        tag_b = aliased(FinanceTag)
        amount_column = _spend_amount(currency)
        shared = func.count(Transaction.id)
        query = (
            select(tag_a.id, tag_a.name, tag_b.id, tag_b.name, shared, func.coalesce(func.sum(amount_column), 0))
            .join(link_a, link_a.c.transaction_id == Transaction.id)
            .join(link_b, and_(link_b.c.transaction_id == Transaction.id, link_a.c.tag_id < link_b.c.tag_id))
            .join(tag_a, tag_a.id == link_a.c.tag_id)
            .join(tag_b, tag_b.id == link_b.c.tag_id)
            .where(*_spend_scope(from_date, to_date, account_id, currency, tags, tags_mode))
            .group_by(tag_a.id, tag_a.name, tag_b.id, tag_b.name)
            .having(shared >= min_count)
            .order_by(shared.desc(), func.sum(amount_column).desc(), tag_a.name, tag_b.name)
        )
        result = await self._session.execute(query)
        return [(row[0], row[1], row[2], row[3], row[4], Decimal(str(row[5]))) for row in result.all()]

    async def get_earliest_transaction_date(self, account_id: int | None = None) -> date | None:
        query = select(func.min(Transaction.date))
        if account_id is not None:
            query = query.where(Transaction.account_id == account_id)
        result = await self._session.execute(query)
        value = result.scalar()
        return value.date() if value is not None else None

    async def get_transaction_counts(
        self,
        from_date: date,
        to_date: date,
        group_by: str,
        account_id: int | None = None,
    ) -> list[tuple[str, int, int, list[dict]]]:
        """Transaction counts bucketed by day or month, regardless of type/currency --
        unlike get_spending_over_time, used to show which periods have any imported
        data at all (the finance data-coverage page), not to total spend.

        Also reports, per bucket, how many of those transactions are unresolved
        transfers (type='transfer' with no confirmed counterpart_transaction_id --
        see TransactionService.link_transfer). A transfer left dangling like this is a
        signal the *other* leg's account statement may not have been imported yet for
        that period, even though this account's own coverage looks complete -- the
        4th tuple element names which account(s), via counterpart_account_id (an
        unconfirmed guess, but the best hint available), so the coverage page can
        point at the specific statement that's still missing instead of just flagging
        "something's unresolved".
        """
        from app.features.finance.accounts.tables import Account

        counterpart = aliased(Account)
        bucket = func.date_trunc(group_by, Transaction.date)
        is_unmatched = and_(
            Transaction.type == "transfer", Transaction.counterpart_transaction_id.is_(None)
        )
        unmatched_transfer = case((is_unmatched, 1), else_=0)
        missing_accounts = func.jsonb_agg(
            func.distinct(func.jsonb_build_object("id", counterpart.id, "name", counterpart.name))
        ).filter(and_(is_unmatched, counterpart.id.is_not(None)))
        query = (
            select(
                bucket,
                func.count(Transaction.id),
                func.coalesce(func.sum(unmatched_transfer), 0),
                missing_accounts,
            )
            .outerjoin(counterpart, Transaction.counterpart_account_id == counterpart.id)
            .where(Transaction.date >= from_date, Transaction.date <= to_date)
            .group_by(bucket)
            .order_by(bucket)
        )
        if account_id is not None:
            query = query.where(Transaction.account_id == account_id)
        result = await self._session.execute(query)
        key_format = "%Y-%m" if group_by == "month" else "%Y-%m-%d"
        return [
            (row[0].strftime(key_format), row[1], int(row[2]), row[3] or [])
            for row in result.all()
        ]

    async def get_spending_by_account(
        self,
        from_date: date,
        to_date: date,
        category_id: int | None = None,
        currency: str = "EUR",
    ) -> list[tuple[int | None, str | None, Decimal, int]]:
        from app.features.finance.accounts.tables import Account

        amount_column = _spend_amount(currency)
        query = (
            select(
                Transaction.account_id,
                Account.name,
                func.coalesce(func.sum(amount_column), 0),
                func.count(Transaction.id),
            )
            .outerjoin(Account, Transaction.account_id == Account.id)
            .where(
                _spend_condition("expense"),
                Transaction.date >= from_date,
                Transaction.date <= to_date,
            )
            .group_by(Transaction.account_id, Account.name)
            .order_by(func.sum(amount_column).desc())
        )
        if currency != GLOBAL_CURRENCY:
            query = query.where(Transaction.currency == currency)
        if category_id is not None:
            query = query.where(Transaction.category_id == category_id)
        result = await self._session.execute(query)
        return [
            (row[0], row[1], Decimal(str(row[2])), row[3])
            for row in result.all()
        ]

    async def get_ledger_events(
        self, to_date: date, currency: str = "EUR", from_date: date | None = None
    ) -> list[tuple[int, date, Decimal]]:
        """Every balance-affecting event across all tracked accounts, as
        (account_id, date, signed delta) triples -- the raw material for
        reconstructing a running per-account (and total) balance over time.

        Every transaction only ever moves its own account's balance by its own
        amount -- expense debits (stored as an unsigned magnitude); income and
        transfer both already store their real signed delta directly, so they're
        used as-is (see TransactionService._account_delta). counterpart_account_id
        is pure linking metadata, never a second account's balance mutation here
        either: the counterpart's own balance comes from its own transaction row
        (an independently-imported/confirmed leg, or a mirror), so crediting it a
        second time from this row would double-count it -- mirrors
        Account.balance's own incremental maintenance so the two never disagree.

        With from_date only events on or after it are returned; their predecessors
        collapse into get_ledger_total_before so a trailing-window chart doesn't load
        the whole history.
        """
        amount_column = _amount_column(currency)
        delta = case((Transaction.type == "expense", -amount_column), else_=amount_column)

        query = select(Transaction.account_id, Transaction.date, delta).where(
            Transaction.date <= to_date
        )
        if from_date is not None:
            query = query.where(Transaction.date >= from_date)
        if currency != GLOBAL_CURRENCY:
            query = query.where(Transaction.currency == currency)

        result = await self._session.execute(query)
        return [
            (row[0], row[1].date() if hasattr(row[1], "date") else row[1], Decimal(str(row[2])))
            for row in result.all()
        ]

    async def get_ledger_total_before(self, before_date: date, currency: str = "EUR") -> Decimal:
        """Sum of every get_ledger_events delta strictly before before_date, computed in SQL."""
        amount_column = _amount_column(currency)
        delta = case((Transaction.type == "expense", -amount_column), else_=amount_column)

        query = select(func.coalesce(func.sum(delta), 0)).where(Transaction.date < before_date)
        if currency != GLOBAL_CURRENCY:
            query = query.where(Transaction.currency == currency)

        result = await self._session.execute(query)
        return Decimal(str(result.scalar()))

    async def list_missing_amount_eur(self, limit: int = 1000) -> list[Transaction]:
        result = await self._session.execute(
            select(Transaction)
            .where(Transaction.amount_eur.is_(None))
            .order_by(Transaction.id)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def set_amount_eur(self, transaction_id: int, amount: Decimal, amount_eur: Decimal) -> None:
        await self._session.execute(
            update(Transaction)
            .where(Transaction.id == transaction_id)
            .values(amount_eur=_signed_eur(amount, amount_eur))
        )
        await self._session.commit()

    async def count_missing_amount_eur(self) -> int:
        result = await self._session.execute(
            select(func.count(Transaction.id)).where(Transaction.amount_eur.is_(None))
        )
        return result.scalar_one()
