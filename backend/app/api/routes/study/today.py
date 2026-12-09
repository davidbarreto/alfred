from fastapi import APIRouter, Depends, Query

from app.api.auth import require_auth
from app.dependencies import StudyItemServiceDep, StudyTodayServiceDep
from app.features.study.logs.schemas import StudyLogEntryRead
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
    service: StudyItemServiceDep, limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0)
):
    return await service.get_recent_logs(limit, offset)
