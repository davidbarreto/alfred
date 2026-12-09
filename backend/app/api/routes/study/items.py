from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status

from app.api.auth import require_auth
from app.dependencies import StudyItemServiceDep, StudyScoreServiceDep
from app.features.study.items.service import InvalidItemActionError, UnitNotInPlanError
from app.features.study.logs.schemas import StudyLogCreate, StudyLogRead
from app.features.study.plans.schemas import StudyPlanItemRead, StudyPlanItemUpdate
from app.features.study.scores.formats import ScoreValidationError

router = APIRouter(prefix="/study/items", tags=["study"], dependencies=[Depends(require_auth)])

_SOURCE_BY_CLIENT = {"web": "portal", "n8n": "telegram"}


def _source(request: Request) -> str:
    return _SOURCE_BY_CLIENT.get(request.headers.get("x-alfred-client", ""), "mcp")


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study item not found")


def _conflict(exc: InvalidItemActionError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("/{item_id}", response_model=StudyPlanItemRead)
async def get_item(item_id: int, service: StudyItemServiceDep):
    item = await service.get_item(item_id)
    if item is None:
        raise _not_found()
    return item


@router.patch("/{item_id}", response_model=StudyPlanItemRead)
async def update_item(item_id: int, data: StudyPlanItemUpdate, service: StudyItemServiceDep):
    try:
        item = await service.update_item(item_id, data)
    except InvalidItemActionError as exc:
        raise _conflict(exc) from exc
    except UnitNotInPlanError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if item is None:
        raise _not_found()
    return item


@router.get("/{item_id}/logs", response_model=list[StudyLogRead])
async def get_logs(item_id: int, service: StudyItemServiceDep, limit: int = 50):
    if await service.get_item(item_id) is None:
        raise _not_found()
    return await service.get_logs(item_id, limit)


@router.post("/{item_id}/log", response_model=StudyLogRead, status_code=status.HTTP_201_CREATED)
async def log_item(item_id: int, data: StudyLogCreate, request: Request, service: StudyItemServiceDep):
    try:
        log = await service.log_item(item_id, data, data.source or _source(request))
    except InvalidItemActionError as exc:
        raise _conflict(exc) from exc
    if log is None:
        raise _not_found()
    return log


@router.post("/{item_id}/skip", response_model=StudyPlanItemRead)
async def skip_item(item_id: int, service: StudyItemServiceDep):
    try:
        item = await service.skip_item(item_id)
    except InvalidItemActionError as exc:
        raise _conflict(exc) from exc
    if item is None:
        raise _not_found()
    return item


@router.post("/{item_id}/objective-reached", response_model=StudyPlanItemRead)
async def objective_reached(item_id: int, service: StudyItemServiceDep):
    try:
        item = await service.mark_objective_reached(item_id)
    except InvalidItemActionError as exc:
        raise _conflict(exc) from exc
    if item is None:
        raise _not_found()
    return item


@router.post("/{item_id}/retire", response_model=StudyPlanItemRead)
async def retire_item(item_id: int, service: StudyItemServiceDep):
    item = await service.retire_item(item_id)
    if item is None:
        raise _not_found()
    return item


@router.put("/{item_id}/score", response_model=StudyPlanItemRead)
async def set_score(item_id: int, service: StudyScoreServiceDep, file: UploadFile = File(...)):
    """A multipart upload: Guitar Pro (.gp/.gp3/.gp4/.gp5/.gpx), MusicXML (.musicxml/.xml/.mxl) or .alphatex, at most
    5 MB, checked by content. Replaces any earlier file."""
    try:
        item = await service.set_score(item_id, file.filename, await file.read())
    except ScoreValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if item is None:
        raise _not_found()
    return item


@router.delete("/{item_id}/score", response_model=StudyPlanItemRead)
async def remove_score(item_id: int, service: StudyScoreServiceDep):
    item = await service.remove_score(item_id)
    if item is None:
        raise _not_found()
    return item


@router.get("/{item_id}/score", response_class=Response)
async def get_score(item_id: int, service: StudyScoreServiceDep):
    """The item's score: the uploaded file, else its ```alphatex block, else its ```theory block rendered to alphaTex.
    `X-Score-Format` says which player input it is: gp, musicxml or alphatex."""
    if (score := await service.read_score(item_id)) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This item has no score")
    return Response(
        content=score.data, media_type=score.format.media_type,
        headers={"X-Score-Format": score.format.name, "Cache-Control": "private, no-cache"},
    )
