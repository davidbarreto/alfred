from fastapi import APIRouter, Depends

from app.api.auth import require_auth
from app.dependencies import CultureSettingsServiceDep
from app.features.culture.settings.schemas import CultureSettingsRead, CultureSettingsUpdate

router = APIRouter(prefix="/culture/settings", tags=["culture"], dependencies=[Depends(require_auth)])


@router.get("", response_model=CultureSettingsRead)
async def get_culture_settings(service: CultureSettingsServiceDep) -> CultureSettingsRead:
    return await service.get()


@router.put("", response_model=CultureSettingsRead)
async def update_culture_settings(
    request: CultureSettingsUpdate, service: CultureSettingsServiceDep
) -> CultureSettingsRead:
    return await service.update(request)
