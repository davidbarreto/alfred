from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.finance.loans.schemas import LoanCreate, LoanUpdate
from app.features.finance.loans.tables import Loan


class LoanRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, loan_id: int) -> Loan | None:
        result = await self._session.execute(select(Loan).where(Loan.id == loan_id))
        return result.scalars().first()

    async def list(self, status: str | None = None) -> list[Loan]:
        query = select(Loan).order_by(Loan.id)
        if status is not None:
            query = query.where(Loan.status == status)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def create(self, data: LoanCreate) -> Loan:
        loan = Loan(**data.model_dump())
        self._session.add(loan)
        await self._session.commit()
        await self._session.refresh(loan)
        return loan

    async def update(self, loan_id: int, data: LoanUpdate) -> Loan | None:
        loan = await self.get(loan_id)
        if loan is None:
            return None
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(loan, field, value)
        await self._session.commit()
        await self._session.refresh(loan)
        return loan
