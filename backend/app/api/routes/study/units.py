from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.auth import require_auth
from app.dependencies import StudyPlanServiceDep, StudyTrackServiceDep, StudyUnitServiceDep
from app.features.study.plans.schemas import StudyPlanRead
from app.features.study.units.schemas import (
    StudyPathCreate,
    StudyUnitCreate,
    StudyUnitReorder,
    StudyUnitUpdate,
    StudyUnitWithItemsRead,
)
from app.features.study.units.service import InvalidUnitActionError

router = APIRouter(prefix="/study", tags=["study"], dependencies=[Depends(require_auth)])


def _plan_not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study plan not found")


def _unit_not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study unit not found")


def _conflict(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.post("/paths", response_model=StudyPlanRead, status_code=status.HTTP_201_CREATED)
async def create_path(data: StudyPathCreate, plans: StudyPlanServiceDep, tracks: StudyTrackServiceDep):
    """A plan with ordered units: goes live (first unit current) when it fits its track's share, else backlog."""
    if await tracks.get_track(data.track_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study track not found")
    return await plans.create_path(data)


@router.get("/plans/{plan_id}/units", response_model=list[StudyUnitWithItemsRead])
async def list_units(plan_id: int, service: StudyUnitServiceDep):
    units = await service.get_units(plan_id)
    if units is None:
        raise _plan_not_found()
    return units


@router.post("/plans/{plan_id}/units", response_model=list[StudyUnitWithItemsRead], status_code=status.HTTP_201_CREATED)
async def add_unit(plan_id: int, data: StudyUnitCreate, service: StudyUnitServiceDep):
    """Insert a unit (locked) at `position` or at the end; returns the plan's units."""
    try:
        units = await service.add_unit(plan_id, data)
    except InvalidUnitActionError as exc:
        raise _conflict(exc) from exc
    if units is None:
        raise _plan_not_found()
    return units


@router.post("/plans/{plan_id}/units/reorder", response_model=list[StudyUnitWithItemsRead])
async def reorder_units(plan_id: int, data: StudyUnitReorder, service: StudyUnitServiceDep):
    try:
        units = await service.reorder_units(plan_id, data.unit_ids)
    except InvalidUnitActionError as exc:
        raise _conflict(exc) from exc
    if units is None:
        raise _plan_not_found()
    return units


@router.patch("/units/{unit_id}", response_model=StudyUnitWithItemsRead)
async def update_unit(unit_id: int, data: StudyUnitUpdate, service: StudyUnitServiceDep):
    unit = await service.update_unit(unit_id, data)
    if unit is None:
        raise _unit_not_found()
    return unit


@router.delete("/units/{unit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_unit(unit_id: int, service: StudyUnitServiceDep):
    try:
        deleted = await service.delete_unit(unit_id)
    except InvalidUnitActionError as exc:
        raise _conflict(exc) from exc
    if not deleted:
        raise _unit_not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/units/{unit_id}/reached", response_model=StudyPlanRead)
async def unit_reached(unit_id: int, service: StudyUnitServiceDep):
    """Close the current unit and unlock the next; returns the plan (completion_suggested after the last one)."""
    try:
        plan = await service.reach_unit(unit_id)
    except InvalidUnitActionError as exc:
        raise _conflict(exc) from exc
    if plan is None:
        raise _unit_not_found()
    return plan
