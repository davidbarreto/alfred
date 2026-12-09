from fastapi import APIRouter, Depends

from app.api.auth import require_auth
from app.dependencies import StudyTodayServiceDep
from app.features.study.today.schemas import StudyBudgetRead, StudyTodayRead

router = APIRouter(prefix="/study", tags=["study"], dependencies=[Depends(require_auth)])


@router.get("/today", response_model=StudyTodayRead)
async def get_today(service: StudyTodayServiceDep):
    return await service.get_today()


@router.get("/budget", response_model=StudyBudgetRead)
async def get_budget(service: StudyTodayServiceDep):
    return await service.get_budget()
