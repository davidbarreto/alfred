from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_auth
from app.dependencies import SpotifyImportServiceDep
from app.features.culture.imports.schemas import SpotifyDisconnected, SpotifyStatus
from app.features.culture.imports.service import SpotifyNotConfiguredError, SpotifyStateError
from app.integrations.spotify.client import SpotifyError

router = APIRouter(prefix="/integration/spotify", tags=["integrations"])


def _unavailable(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))


@router.get("/status", response_model=SpotifyStatus, dependencies=[Depends(require_auth)])
async def get_status(service: SpotifyImportServiceDep) -> SpotifyStatus:
    return await service.status()


@router.get("/oauth/url", dependencies=[Depends(require_auth)])
async def get_oauth_url(service: SpotifyImportServiceDep) -> dict[str, str]:
    try:
        return {"url": service.authorize_url()}
    except SpotifyNotConfiguredError as exc:
        raise _unavailable(exc)


# No auth: Spotify redirects the browser here. The signed `state` ties it to a flow started with the API token.
@router.get("/oauth/callback")
async def oauth_callback(
    service: SpotifyImportServiceDep,
    state: str = Query(...),
    code: str | None = Query(None),
    error: str | None = Query(None),
) -> dict[str, str]:
    if error or not code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Spotify sign-in was not completed: {error}")
    try:
        await service.complete_authorization(code, state)
    except SpotifyStateError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except SpotifyNotConfiguredError as exc:
        raise _unavailable(exc)
    except SpotifyError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    return {"status": "ok", "message": "Spotify connected. You can close this tab."}


@router.delete("", response_model=SpotifyDisconnected, dependencies=[Depends(require_auth)])
async def disconnect(service: SpotifyImportServiceDep) -> SpotifyDisconnected:
    return await service.disconnect()
