from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.auth import require_auth
from app.dependencies import IdeaServiceDep
from app.features.travel.errors import TravelNotFoundError
from app.features.travel.ideas.schemas import (
    IdeaBook, IdeaCreate, IdeaDetail, IdeaFilters, IdeaRead, IdeaUpdate, PriceCreate, PriceFigures, PriceRead,
)
from pydantic import BaseModel

router = APIRouter(prefix="/travel/ideas", tags=["travel"], dependencies=[Depends(require_auth)])


class IdeaPrices(BaseModel):
    prices: list[PriceRead]
    figures: PriceFigures


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("", response_model=list[IdeaRead])
async def list_ideas(service: IdeaServiceDep, filters: IdeaFilters = Depends()) -> list[IdeaRead]:
    return await service.get_ideas(filters)


@router.post("", response_model=IdeaDetail, status_code=status.HTTP_201_CREATED)
async def create_idea(request: IdeaCreate, service: IdeaServiceDep) -> IdeaDetail:
    try:
        return await service.create_idea(request)
    except TravelNotFoundError as exc:
        raise _not_found(exc)


@router.get("/{idea_id}", response_model=IdeaDetail)
async def get_idea(idea_id: int, service: IdeaServiceDep) -> IdeaDetail:
    idea = await service.get_idea(idea_id)
    if idea is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Idea not found")
    return idea


@router.patch("/{idea_id}", response_model=IdeaDetail)
async def update_idea(idea_id: int, request: IdeaUpdate, service: IdeaServiceDep) -> IdeaDetail:
    try:
        idea = await service.update_idea(idea_id, request)
    except TravelNotFoundError as exc:
        raise _not_found(exc)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    if idea is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Idea not found")
    return idea


@router.post("/{idea_id}/book", response_model=IdeaDetail)
async def book_idea(idea_id: int, request: IdeaBook, service: IdeaServiceDep) -> IdeaDetail:
    try:
        idea = await service.book_idea(idea_id, request.trip_id)
    except TravelNotFoundError as exc:
        raise _not_found(exc)
    if idea is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Idea not found")
    return idea


@router.delete("/{idea_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_idea(idea_id: int, service: IdeaServiceDep) -> Response:
    if not await service.delete_idea(idea_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Idea not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{idea_id}/prices", response_model=IdeaPrices)
async def list_prices(idea_id: int, service: IdeaServiceDep) -> IdeaPrices:
    found = await service.get_prices(idea_id)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Idea not found")
    return IdeaPrices(prices=found[0], figures=found[1])


@router.post("/{idea_id}/prices", response_model=PriceRead, status_code=status.HTTP_201_CREATED)
async def add_price(idea_id: int, request: PriceCreate, service: IdeaServiceDep) -> PriceRead:
    try:
        return await service.add_price(idea_id, request)
    except TravelNotFoundError as exc:
        raise _not_found(exc)


@router.delete("/{idea_id}/prices/{price_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_price(idea_id: int, price_id: int, service: IdeaServiceDep) -> Response:
    if not await service.delete_price(idea_id, price_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Price not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
