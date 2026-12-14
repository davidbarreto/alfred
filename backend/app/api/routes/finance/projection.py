from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.auth import require_auth
from app.dependencies import ProjectionServiceDep
from app.features.finance.projection.schemas import ProjectionResponse
from app.features.finance.projection.simulation import HORIZON_MONTHS

router = APIRouter(prefix="/finance/projection", tags=["finance"], dependencies=[Depends(require_auth)])


@router.get("", response_model=ProjectionResponse)
async def projection(
    service: ProjectionServiceDep,
    extra_monthly: Annotated[Decimal, Query(description="Extra surplus (positive) or extra spending (negative) every month")] = Decimal(0),
    one_off_amount: Annotated[Decimal, Query(ge=0, description="A purchase to add (a one-off cost)")] = Decimal(0),
    one_off_in_months: Annotated[int, Query(ge=1, le=HORIZON_MONTHS)] = 1,
    prepay_loan_id: Annotated[int | None, Query()] = None,
    prepay_amount: Annotated[Decimal, Query(ge=0)] = Decimal(0),
    months: Annotated[int, Query(ge=12, le=HORIZON_MONTHS)] = HORIZON_MONTHS,
    series: Annotated[bool, Query()] = False,
):
    return await service.project(extra_monthly, one_off_amount, one_off_in_months, prepay_loan_id, prepay_amount, months, series)
