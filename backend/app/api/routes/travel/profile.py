from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_auth
from app.dependencies import TravelProfileServiceDep
from app.features.travel.profile.schemas import PtoNeed, TravelProfileRead

router = APIRouter(prefix="/travel/profile", tags=["travel"], dependencies=[Depends(require_auth)])


@router.get("", response_model=TravelProfileRead)
async def get_travel_profile(service: TravelProfileServiceDep) -> TravelProfileRead:
    return await service.get()


@router.get("/pto", response_model=PtoNeed)
async def get_pto_needed(
    service: TravelProfileServiceDep, start: date = Query(...), end: date = Query(...)
) -> PtoNeed:
    if end < start:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="end must not be before start")
    return await service.pto_needed(start, end)
