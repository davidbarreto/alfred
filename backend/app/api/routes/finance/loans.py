from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_auth
from app.dependencies import LoanServiceDep
from app.features.finance.loans.schemas import (
    LoanCreate,
    LoanProjection,
    LoanSchedule,
    LoanStatusValue,
    LoanUpdate,
    LoanWhatIf,
)

router = APIRouter(prefix="/finance/loans", tags=["finance"], dependencies=[Depends(require_auth)])


@router.get("", response_model=list[LoanProjection])
async def list_loans(service: LoanServiceDep, status_filter: Annotated[LoanStatusValue | None, Query(alias="status")] = None):
    return await service.list(status_filter)


@router.post("", response_model=LoanProjection, status_code=status.HTTP_201_CREATED)
async def create_loan(request: LoanCreate, service: LoanServiceDep):
    return await service.create(request)


@router.get("/{loan_id}", response_model=LoanProjection)
async def get_loan(loan_id: int, service: LoanServiceDep):
    loan = await service.get(loan_id)
    if loan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found")
    return loan


@router.patch("/{loan_id}", response_model=LoanProjection)
async def update_loan(loan_id: int, request: LoanUpdate, service: LoanServiceDep):
    loan = await service.update(loan_id, request)
    if loan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found")
    return loan


@router.get("/{loan_id}/schedule", response_model=LoanSchedule)
async def loan_schedule(
    loan_id: int,
    service: LoanServiceDep,
    extra_monthly: Annotated[Decimal, Query(ge=0)] = Decimal("0"),
    lump: Annotated[Decimal, Query(ge=0)] = Decimal("0"),
):
    result = await service.schedule(loan_id, extra_monthly, lump)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found")
    return result


@router.get("/{loan_id}/what-if", response_model=LoanWhatIf)
async def loan_what_if(
    loan_id: int,
    service: LoanServiceDep,
    extra_monthly: Annotated[Decimal, Query(ge=0)] = Decimal("0"),
    lump: Annotated[Decimal, Query(ge=0)] = Decimal("0"),
):
    result = await service.what_if(loan_id, extra_monthly, lump)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found")
    return result
