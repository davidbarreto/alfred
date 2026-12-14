from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.loans.amortization import LoanTerms, loan_status, remaining_schedule, what_if
from app.features.finance.loans.repository import LoanRepository
from app.features.finance.loans.schemas import (
    LoanCreate,
    LoanProjection,
    LoanRead,
    LoanSchedule,
    LoanSchedulePoint,
    LoanUpdate,
    LoanWhatIf,
)
from app.features.finance.loans.tables import Loan
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)


def _terms(loan: Loan) -> LoanTerms:
    return LoanTerms(
        principal=loan.principal, annual_rate=loan.annual_rate, start_date=loan.start_date, term_months=loan.term_months,
        monthly_payment=loan.monthly_payment, balance_left=loan.balance_left, balance_as_of=loan.balance_as_of,
    )


def project(loan: Loan, today: date) -> LoanProjection:
    computed = loan_status(_terms(loan), today)
    return LoanProjection(
        **LoanRead.model_validate(loan).model_dump(),
        as_of=today,
        computed_balance_left=computed.balance_left,
        principal_repaid=computed.principal_repaid,
        progress_percent=computed.progress_percent,
        next_payment_date=computed.next_payment_date,
        next_payment_interest=computed.next_payment_interest,
        next_payment_principal=computed.next_payment_principal,
        payoff_date=computed.payoff_date,
        payments_remaining=computed.payments_remaining,
        interest_remaining=computed.interest_remaining,
        never_paid_off=computed.never_paid_off,
    )


class LoanService:

    def __init__(self, session: AsyncSession) -> None:
        self._repo = LoanRepository(session)

    async def list(self, loan_status_filter: str | None = None) -> list[LoanProjection]:
        today = local_today()
        return [project(loan, today) for loan in await self._repo.list(loan_status_filter)]

    async def get(self, loan_id: int) -> LoanProjection | None:
        loan = await self._repo.get(loan_id)
        return project(loan, local_today()) if loan else None

    async def create(self, data: LoanCreate) -> LoanProjection:
        loan = await self._repo.create(data)
        logger.info("Loan created: id=%d name=%r", loan.id, loan.name)
        return project(loan, local_today())

    async def update(self, loan_id: int, data: LoanUpdate) -> LoanProjection | None:
        fields = data.model_dump(exclude_unset=True)
        if ("balance_left" in fields) != ("balance_as_of" in fields):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="balance_left and balance_as_of go together")
        loan = await self._repo.update(loan_id, data)
        if loan is None:
            logger.debug("Loan update: id=%d not found", loan_id)
            return None
        logger.info("Loan updated: id=%d fields=%s", loan_id, list(fields))
        return project(loan, local_today())

    async def schedule(self, loan_id: int, extra_monthly: Decimal, lump: Decimal) -> LoanSchedule | None:
        loan = await self._repo.get(loan_id)
        if loan is None:
            return None
        today = local_today()
        balance, installments = remaining_schedule(_terms(loan), today, extra_monthly, lump)
        never = bool(installments) and installments[0].principal <= 0
        return LoanSchedule(
            loan_id=loan_id, as_of=today, extra_monthly=extra_monthly, lump=lump, balance_now=balance, never_paid_off=never,
            points=[] if never else [
                LoanSchedulePoint(due=i.due, interest=i.interest, principal=i.principal, balance_after=i.balance_after)
                for i in installments
            ],
        )

    async def what_if(self, loan_id: int, extra_monthly: Decimal, lump: Decimal) -> LoanWhatIf | None:
        loan = await self._repo.get(loan_id)
        if loan is None:
            return None
        result = what_if(_terms(loan), local_today(), extra_monthly, lump, loan.early_repayment_fee_percent)
        return LoanWhatIf(
            loan_id=loan_id, extra_monthly=extra_monthly, lump=lump, months_saved=result.months_saved,
            interest_saved=result.interest_saved, new_payoff_date=result.new_payoff_date, fee=result.fee,
            net_saving=result.net_saving, fee_known=result.fee_known,
        )
