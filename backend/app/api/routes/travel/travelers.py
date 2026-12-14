from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.auth import require_auth
from app.dependencies import TravelerServiceDep
from app.features.travel.errors import TravelNotFoundError
from app.features.travel.travelers.schemas import TravelerCreate, TravelerRead, TravelerUpdate

router = APIRouter(prefix="/travel", tags=["travel"], dependencies=[Depends(require_auth)])


@router.get("/trips/{trip_id}/travelers", response_model=list[TravelerRead])
async def list_travelers(trip_id: int, service: TravelerServiceDep) -> list[TravelerRead]:
    try:
        return await service.get_travelers(trip_id)
    except TravelNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post("/travelers", response_model=TravelerRead, status_code=status.HTTP_201_CREATED)
async def create_traveler(request: TravelerCreate, service: TravelerServiceDep) -> TravelerRead:
    try:
        return await service.create_traveler(request)
    except TravelNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/travelers/{traveler_id}", response_model=TravelerRead)
async def get_traveler(traveler_id: int, service: TravelerServiceDep) -> TravelerRead:
    traveler = await service.get_traveler(traveler_id)
    if traveler is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Traveler not found")
    return traveler


@router.patch("/travelers/{traveler_id}", response_model=TravelerRead)
async def update_traveler(traveler_id: int, request: TravelerUpdate, service: TravelerServiceDep) -> TravelerRead:
    try:
        traveler = await service.update_traveler(traveler_id, request)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    if traveler is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Traveler not found")
    return traveler


@router.delete("/travelers/{traveler_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_traveler(traveler_id: int, service: TravelerServiceDep) -> Response:
    if not await service.delete_traveler(traveler_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Traveler not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
