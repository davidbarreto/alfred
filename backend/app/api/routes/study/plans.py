from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.auth import require_auth
from app.dependencies import (
    StudyItemServiceDep,
    StudyPlanGeneratorServiceDep,
    StudyPlanServiceDep,
    StudyTrackServiceDep,
)
from app.features.study.generator.service import PlanGenerationError, StudyTrackNotFoundError
from app.features.study.items.service import UnitNotInPlanError
from app.features.study.plans.schemas import (
    StudyPlanCreate,
    StudyPlanFilters,
    StudyPlanItemCreate,
    StudyPlanItemRead,
    StudyPlanRead,
    StudyPlansOverview,
    StudyPlanUpdate,
)
from app.features.study.plans.repository import PlanHasLogsError
from app.features.study.plans.service import InvalidPlanTransitionError, PlanDoesNotFitError

router = APIRouter(prefix="/study/plans", tags=["study"], dependencies=[Depends(require_auth)])


def _transition_conflict(exc: InvalidPlanTransitionError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=f"Cannot {exc.action} this plan: it is {exc.status}",
    )


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study plan not found")


@router.get("", response_model=list[StudyPlanRead])
async def list_plans(service: StudyPlanServiceDep, filters: StudyPlanFilters = Depends()):
    return await service.get_plans(filters)


@router.post("", response_model=StudyPlanRead, status_code=status.HTTP_201_CREATED)
async def create_plan(data: StudyPlanCreate, service: StudyPlanServiceDep, tracks: StudyTrackServiceDep):
    """Goes live when its weekly cost fits its track's share, else waits in the backlog (`fit_note` says why)."""
    if await tracks.get_track(data.track_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study track not found")
    return await service.create_plan(data)


@router.get("/overview", response_model=StudyPlansOverview)
async def get_overview(service: StudyPlanServiceDep):
    return await service.get_overview()


@router.post("/generate", response_model=StudyPlanRead, status_code=status.HTTP_201_CREATED)
async def generate_plan(service: StudyPlanGeneratorServiceDep):
    try:
        return await service.generate_from_cs_stats()
    except StudyTrackNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study track not found") from exc
    except PlanGenerationError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.get("/{plan_id}", response_model=StudyPlanRead)
async def get_plan(plan_id: int, service: StudyPlanServiceDep):
    plan = await service.get_plan(plan_id)
    if plan is None:
        raise _not_found()
    return plan


@router.patch("/{plan_id}", response_model=StudyPlanRead)
async def update_plan(plan_id: int, data: StudyPlanUpdate, service: StudyPlanServiceDep):
    """Title, goal, priority or tags; the status changes only through the actions below."""
    plan = await service.update_plan(plan_id, data)
    if plan is None:
        raise _not_found()
    return plan


@router.post("/{plan_id}/activate", response_model=StudyPlanRead)
async def activate_plan(plan_id: int, service: StudyPlanServiceDep):
    try:
        plan = await service.activate_plan(plan_id)
    except InvalidPlanTransitionError as exc:
        raise _transition_conflict(exc) from exc
    except PlanDoesNotFitError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.note) from exc
    if plan is None:
        raise _not_found()
    return plan


@router.post("/{plan_id}/complete", response_model=StudyPlanRead)
async def complete_plan(plan_id: int, service: StudyPlanServiceDep):
    try:
        plan = await service.complete_plan(plan_id)
    except InvalidPlanTransitionError as exc:
        raise _transition_conflict(exc) from exc
    if plan is None:
        raise _not_found()
    return plan


@router.post("/{plan_id}/abandon", response_model=StudyPlanRead)
async def abandon_plan(plan_id: int, service: StudyPlanServiceDep):
    try:
        plan = await service.abandon_plan(plan_id)
    except InvalidPlanTransitionError as exc:
        raise _transition_conflict(exc) from exc
    if plan is None:
        raise _not_found()
    return plan


@router.delete("/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_plan(plan_id: int, service: StudyPlanServiceDep):
    try:
        deleted = await service.delete_plan(plan_id)
    except PlanHasLogsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not deleted:
        raise _not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{plan_id}/items", response_model=StudyPlanItemRead, status_code=status.HTTP_201_CREATED)
async def add_item(plan_id: int, data: StudyPlanItemCreate, plans: StudyPlanServiceDep, items: StudyItemServiceDep):
    if await plans.get_plan(plan_id) is None:
        raise _not_found()
    try:
        return await items.create_item(plan_id, data)
    except UnitNotInPlanError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
