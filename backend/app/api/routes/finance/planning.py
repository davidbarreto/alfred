from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.auth import require_auth
from app.dependencies import AffordabilityServiceDep, PlanningServiceDep, UpcomingServiceDep
from app.features.finance.affordability.schemas import WishlistAffordability
from app.features.finance.planning.schemas import CashFlowResponse, EmergencyFundResponse
from app.features.finance.upcoming.schemas import UpcomingResponse

router = APIRouter(prefix="/finance/planning", tags=["finance"], dependencies=[Depends(require_auth)])


@router.get("/cash-flow", response_model=CashFlowResponse)
async def cash_flow(service: PlanningServiceDep, months: Annotated[int, Query(ge=1, le=12)] = 6):
    return await service.cash_flow(months)


@router.get("/emergency-fund", response_model=EmergencyFundResponse)
async def emergency_fund(service: PlanningServiceDep):
    return await service.emergency_fund()


@router.get("/upcoming", response_model=UpcomingResponse)
async def upcoming(service: UpcomingServiceDep, months: Annotated[int, Query(ge=1, le=12)] = 6):
    """Known spending in the next months: planned trips (priced from past trips) and birthdays (unpriced)."""
    return await service.upcoming(months)


@router.get("/wishlist-affordability", response_model=WishlistAffordability)
async def wishlist_affordability(service: AffordabilityServiceDep):
    """What buying each priced wishlist item today does to the plan's milestones."""
    return await service.wishlist()
