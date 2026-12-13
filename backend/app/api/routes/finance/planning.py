from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.auth import require_auth
from app.dependencies import PlanningServiceDep
from app.features.finance.planning.schemas import CashFlowResponse, EmergencyFundResponse

router = APIRouter(prefix="/finance/planning", tags=["finance"], dependencies=[Depends(require_auth)])


@router.get("/cash-flow", response_model=CashFlowResponse)
async def cash_flow(service: PlanningServiceDep, months: Annotated[int, Query(ge=1, le=12)] = 6):
    return await service.cash_flow(months)


@router.get("/emergency-fund", response_model=EmergencyFundResponse)
async def emergency_fund(service: PlanningServiceDep):
    return await service.emergency_fund()
