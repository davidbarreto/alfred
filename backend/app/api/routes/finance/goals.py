from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_auth
from app.dependencies import GoalServiceDep
from app.features.finance.goals.schemas import (
    GoalCreate,
    GoalPlanRead,
    GoalPlanSet,
    GoalProgress,
    GoalUpdate,
)

router = APIRouter(prefix="/finance/goals", tags=["finance"], dependencies=[Depends(require_auth)])


@router.get("", response_model=list[GoalProgress])
async def list_goals(
    service: GoalServiceDep,
    status_filter: Annotated[Literal["active", "achieved", "archived", "all"], Query(alias="status")] = "active",
):
    return await service.list(None if status_filter == "all" else status_filter)


@router.post("", response_model=GoalProgress, status_code=status.HTTP_201_CREATED)
async def create_goal(request: GoalCreate, service: GoalServiceDep):
    return await service.create(request)


@router.get("/{goal_id}", response_model=GoalProgress)
async def get_goal(goal_id: int, service: GoalServiceDep):
    goal = await service.get(goal_id)
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return goal


@router.patch("/{goal_id}", response_model=GoalProgress)
async def update_goal(goal_id: int, request: GoalUpdate, service: GoalServiceDep):
    goal = await service.update(goal_id, request)
    if goal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return goal


@router.get("/{goal_id}/plans", response_model=list[GoalPlanRead])
async def get_goal_plans(goal_id: int, service: GoalServiceDep):
    plans = await service.get_plans(goal_id)
    if plans is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return plans


@router.put("/{goal_id}/plan", response_model=GoalPlanRead)
async def set_goal_plan(goal_id: int, request: GoalPlanSet, service: GoalServiceDep):
    plan = await service.set_plan(goal_id, request)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return plan
