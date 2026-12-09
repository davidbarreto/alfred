import datetime

from fastapi import APIRouter, Depends, Query

from app.api.auth import require_auth
from app.dependencies import StudyItemServiceDep, StudyTodayServiceDep
from app.features.study.logs.schemas import StudyItemProgressRead, StudyLogEntryRead
from app.features.study.today.schemas import StudyBudgetRead, StudyTodayRead

router = APIRouter(prefix="/study", tags=["study"], dependencies=[Depends(require_auth)])


@router.get("/today", response_model=StudyTodayRead)
async def get_today(service: StudyTodayServiceDep):
    return await service.get_today()


@router.get("/budget", response_model=StudyBudgetRead)
async def get_budget(service: StudyTodayServiceDep):
    return await service.get_budget()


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
