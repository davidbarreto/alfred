import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_auth
from app.dependencies import StudyItemServiceDep, StudyTodayServiceDep
from app.features.study.logs.schemas import StudyItemProgressRead, StudyLogEntryRead
from app.features.study.today.schemas import StudyBudgetHistoryRead, StudyBudgetRead, StudyTodayRead

router = APIRouter(prefix="/study", tags=["study"], dependencies=[Depends(require_auth)])


@router.get("/today", response_model=StudyTodayRead)
async def get_today(service: StudyTodayServiceDep, track_id: int | None = Query(default=None)):
    """The day's session; with `track_id`, that track's due items sized to its daily slot (share / 7), whatever the
    day's mode, with the rest marked `extra`."""
    today = await service.get_today(track_id=track_id)
    if today is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not an active study track")
    return today


@router.get("/budget", response_model=StudyBudgetRead)
async def get_budget(service: StudyTodayServiceDep):
    return await service.get_budget()


@router.get("/budget/history", response_model=StudyBudgetHistoryRead)
async def get_budget_history(service: StudyTodayServiceDep, weeks: int = Query(default=12, ge=1, le=52)):
    """Minutes logged per track per week (this week last) against its share, and how many weeks ran over."""
    return await service.get_budget_history(weeks)


@router.get("/logs", response_model=list[StudyLogEntryRead])
async def get_recent_logs(
    service: StudyItemServiceDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    track_id: int | None = Query(default=None),
    since: datetime.date | None = Query(default=None, description="Local date; logs from that day on"),
):
    return await service.get_recent_logs(limit, offset, track_id, since)


@router.get("/logs/progress", response_model=list[StudyItemProgressRead])
async def get_progress(
    service: StudyItemServiceDep,
    since: datetime.date = Query(description="Local date; logs from that day on"),
    track_id: int | None = Query(default=None),
):
    """Per item practised since a date: sessions, minutes, first and last value (what to show a teacher)."""
    return await service.get_progress(since, track_id)
