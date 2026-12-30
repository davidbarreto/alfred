from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from app.features.core.reminders.service import snooze_undated_escalation
from app.features.organizer.tasks.schemas import (
    TaskBoardRead,
    TaskCompletionRead,
    TaskCompletionUpdate,
    TaskRead,
    TaskCreate,
    TaskSnoozeRead,
    TaskUpdate,
    TaskFilters,
)
from app.features.organizer.tasks.service import CompletionConflictError
from app.api.auth import require_auth
from app.dependencies import ReminderSettingsServiceDep, TaskServiceDep, WorkingMemoryServiceDep
from app.shared.utils.timezone import local_today

router = APIRouter(prefix="/organizer/tasks", tags=["organizer"], dependencies=[Depends(require_auth)])

@router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def add_task(request: TaskCreate, service: TaskServiceDep):
    task_read = await service.create_task(request)
    return task_read

@router.patch("/{task_id}", response_model=TaskRead)
async def update_task(task_id: int, request: TaskUpdate, service: TaskServiceDep):
    task_read = await service.update_task(task_id, request)
    return task_read


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(task_id: int, service: TaskServiceDep):
    await service.delete_task(task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

@router.get("", response_model=list[TaskRead])
async def get_tasks(service: TaskServiceDep, filters: TaskFilters = Depends()):
    return await service.get_tasks(filters)


@router.get("/history", response_model=list[TaskCompletionRead])
async def get_completions_history(
    service: TaskServiceDep,
    days: int = Query(90, ge=1, le=365),
):
    return await service.get_completions_history(days)


@router.get("/tags", response_model=list[str])
async def get_task_tags(service: TaskServiceDep):
    return await service.get_distinct_tags()


@router.get("/board", response_model=TaskBoardRead)
async def get_task_board(service: TaskServiceDep):
    return await service.get_board()


@router.get("/completed", response_model=list[TaskRead])
async def get_completed_tasks(
    service: TaskServiceDep,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Finished one-off tasks, latest completion first."""
    return await service.get_completed_one_offs(limit, offset)


@router.get("/{task_id}", response_model=TaskRead)
async def get_task(task_id: int, service: TaskServiceDep):
    task_read = await service.get_task(task_id)
    if task_read is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task_read


@router.get("/{task_id}/completions", response_model=list[TaskCompletionRead])
async def get_task_completions(task_id: int, service: TaskServiceDep):
    result = await service.get_task_completions(task_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return result


@router.patch("/{task_id}/completions/{completion_id}", response_model=TaskCompletionRead)
async def update_task_completion(
    task_id: int, completion_id: int, request: TaskCompletionUpdate, service: TaskServiceDep
):
    try:
        result = await service.update_completion(task_id, completion_id, request)
    except CompletionConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Completion not found")
    return result


@router.delete("/{task_id}/completions/{completion_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task_completion(task_id: int, completion_id: int, service: TaskServiceDep):
    if not await service.delete_completion(task_id, completion_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Completion not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{task_id}/snooze", response_model=TaskSnoozeRead)
async def snooze_task(
    task_id: int,
    service: TaskServiceDep,
    working_memory_service: WorkingMemoryServiceDep,
    reminder_settings: ReminderSettingsServiceDep,
    days: int | None = Query(None, ge=1),
):
    task_read = await service.get_task(task_id)
    if task_read is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if days is None:
        days = (await reminder_settings.get()).undated_task_snooze_days
    expires_at = await snooze_undated_escalation(
        working_memory_service, task_id, days, task_service=service, current_urgency=task_read.urgency
    )
    return TaskSnoozeRead(id=task_id, snoozed_until=expires_at)


@router.post("/{task_id}/complete", response_model=TaskRead)
async def complete_task(
    task_id: int,
    service: TaskServiceDep,
    occurrence_date: date | None = Query(None),
    backdate: bool = Query(False),
):
    try:
        result = await service.complete_task(task_id, occurrence_date, backdate)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if isinstance(result, TaskCompletionRead):
        task_read = await service.get_task(task_id)
        if task_read is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
        task_read.is_done_today = occurrence_date is None or occurrence_date == local_today()
        return task_read
    return result


@router.post("/{task_id}/skip", response_model=TaskRead)
async def skip_task(task_id: int, service: TaskServiceDep, occurrence_date: date | None = Query(None)):
    """Won't do: skips one cycle of a recurring task, cancels a one-off."""
    try:
        result = await service.skip_task(task_id, occurrence_date)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if isinstance(result, TaskCompletionRead):
        result = await service.get_task(task_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return result


@router.post("/{task_id}/cancel", response_model=TaskRead)
async def cancel_task(task_id: int, service: TaskServiceDep):
    try:
        result = await service.cancel_task(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return result
