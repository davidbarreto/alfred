from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.auth import require_auth
from app.dependencies import FavouriteServiceDep
from app.features.culture.favourites.schemas import (
    FavouriteCreate, FavouriteFilters, FavouriteRead, FavouriteUpdate, FavouriteUpsert,
)
from app.features.culture.favourites.service import FavouriteConflictError

router = APIRouter(prefix="/culture/favourites", tags=["culture"], dependencies=[Depends(require_auth)])


def _found(favourite: FavouriteRead | None) -> FavouriteRead:
    if favourite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Favourite not found")
    return favourite


@router.get("", response_model=list[FavouriteRead])
async def list_favourites(service: FavouriteServiceDep, filters: FavouriteFilters = Depends()) -> list[FavouriteRead]:
    return await service.get_favourites(filters)


@router.post("", response_model=FavouriteUpsert, status_code=status.HTTP_201_CREATED)
async def add_favourite(request: FavouriteCreate, response: Response, service: FavouriteServiceDep) -> FavouriteUpsert:
    result = await service.add_favourite(request)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return result


@router.get("/{favourite_id}", response_model=FavouriteRead)
async def get_favourite(favourite_id: int, service: FavouriteServiceDep) -> FavouriteRead:
    return _found(await service.get_favourite(favourite_id))


@router.patch("/{favourite_id}", response_model=FavouriteRead)
async def update_favourite(favourite_id: int, request: FavouriteUpdate, service: FavouriteServiceDep) -> FavouriteRead:
    try:
        return _found(await service.update_favourite(favourite_id, request))
    except FavouriteConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


@router.delete("/{favourite_id}", response_model=FavouriteRead)
async def remove_favourite(favourite_id: int, service: FavouriteServiceDep) -> FavouriteRead:
    return _found(await service.remove_favourite(favourite_id))
