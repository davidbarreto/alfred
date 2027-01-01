from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.auth import require_auth
from app.dependencies import CultureBudgetServiceDep, CultureEventServiceDep
from app.features.culture.budget.schemas import CultureBudgetRead
from app.features.culture.events.schemas import (
    EventActionResult, EventAttend, EventBook, EventCreate, EventDismiss, EventFilters, EventRead, EventUpdate,
    EventUpsert,
)
from app.features.culture.events.service import EventConflictError, EventNotFoundError, EventValidationError
from app.features.location.errors import LocationConflictError, LocationNotFoundError, LocationValidationError

router = APIRouter(prefix="/culture", tags=["culture"], dependencies=[Depends(require_auth)])

_STATUS_BY_ERROR = {
    EventNotFoundError: status.HTTP_404_NOT_FOUND,
    LocationNotFoundError: status.HTTP_404_NOT_FOUND,
    EventConflictError: status.HTTP_409_CONFLICT,
    LocationConflictError: status.HTTP_409_CONFLICT,
    EventValidationError: status.HTTP_422_UNPROCESSABLE_ENTITY,
    LocationValidationError: status.HTTP_422_UNPROCESSABLE_ENTITY,
}
_ERRORS = tuple(_STATUS_BY_ERROR)


def _http(exc: Exception) -> HTTPException:
    code = next(code for error, code in _STATUS_BY_ERROR.items() if isinstance(exc, error))
    return HTTPException(status_code=code, detail=str(exc))


@router.get("/budget", response_model=CultureBudgetRead)
async def get_budget(
    service: CultureBudgetServiceDep, year: int | None = None, include_travel: bool = False
) -> CultureBudgetRead:
    return await service.get_budget(year, include_travel)


@router.get("/events", response_model=list[EventRead])
async def list_events(service: CultureEventServiceDep, filters: EventFilters = Depends()) -> list[EventRead]:
    return await service.get_events(filters)


@router.post("/events", response_model=EventUpsert, status_code=status.HTTP_201_CREATED)
async def add_event(request: EventCreate, response: Response, service: CultureEventServiceDep) -> EventUpsert:
    try:
        result = await service.add_event(request)
    except _ERRORS as exc:
        raise _http(exc)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return result


@router.get("/events/{event_id}", response_model=EventRead)
async def get_event(event_id: int, service: CultureEventServiceDep) -> EventRead:
    try:
        return await service.get_event(event_id)
    except _ERRORS as exc:
        raise _http(exc)


@router.patch("/events/{event_id}", response_model=EventRead)
async def update_event(event_id: int, request: EventUpdate, service: CultureEventServiceDep) -> EventRead:
    try:
        return await service.update_event(event_id, request)
    except _ERRORS as exc:
        raise _http(exc)


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(event_id: int, service: CultureEventServiceDep) -> None:
    try:
        await service.delete_event(event_id)
    except _ERRORS as exc:
        raise _http(exc)


@router.post("/events/{event_id}/interested", response_model=EventActionResult)
async def interested(event_id: int, service: CultureEventServiceDep) -> EventActionResult:
    try:
        return await service.mark_interested(event_id)
    except _ERRORS as exc:
        raise _http(exc)


@router.post("/events/{event_id}/dismiss", response_model=EventRead)
async def dismiss(event_id: int, request: EventDismiss, service: CultureEventServiceDep) -> EventRead:
    try:
        return await service.dismiss(event_id, request.reason)
    except _ERRORS as exc:
        raise _http(exc)


@router.post("/events/{event_id}/book", response_model=EventActionResult)
async def book(event_id: int, request: EventBook, service: CultureEventServiceDep) -> EventActionResult:
    try:
        return await service.book(event_id, request)
    except _ERRORS as exc:
        raise _http(exc)


@router.post("/events/{event_id}/attend", response_model=EventRead)
async def attend(event_id: int, request: EventAttend, service: CultureEventServiceDep) -> EventRead:
    try:
        return await service.attend(event_id, request)
    except _ERRORS as exc:
        raise _http(exc)


@router.post("/events/{event_id}/miss", response_model=EventRead)
async def miss(event_id: int, service: CultureEventServiceDep) -> EventRead:
    try:
        return await service.miss(event_id)
    except _ERRORS as exc:
        raise _http(exc)
