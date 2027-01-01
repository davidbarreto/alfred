from fastapi import APIRouter, Depends, HTTPException, status

from app.api.auth import require_auth
from app.dependencies import SpotifyImportServiceDep
from app.features.culture.imports.schemas import ImportResult, ImportSource
from app.integrations.spotify.client import SpotifyError

router = APIRouter(prefix="/culture/import", tags=["culture"], dependencies=[Depends(require_auth)])


@router.post("/{source}", response_model=ImportResult)
async def import_favourites(source: ImportSource, service: SpotifyImportServiceDep) -> ImportResult:
    """`spotify` is the only source so far. A source that cannot run answers 200 with `skipped`."""
    try:
        return await service.import_favourites()
    except SpotifyError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
