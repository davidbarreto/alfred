import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.auth import require_auth
from app.dependencies import HealthServiceDep
from app.features.finance.health.schemas import HealthResponse, HealthSnapshotCreate, HealthSnapshotRead

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/finance/health", tags=["finance"], dependencies=[Depends(require_auth)])


@router.get("", response_model=HealthResponse)
async def checkup(service: HealthServiceDep):
    """The score, warnings and tips as of now. Nothing is stored."""
    return await service.checkup()


@router.post("/snapshots", response_model=HealthSnapshotRead, status_code=status.HTTP_201_CREATED)
async def store_snapshot(data: HealthSnapshotCreate, service: HealthServiceDep):
    return await service.snapshot(data)


@router.get("/snapshots", response_model=list[HealthSnapshotRead])
async def list_snapshots(service: HealthServiceDep, limit: Annotated[int, Query(ge=1, le=100)] = 12):
    return await service.history(limit)
