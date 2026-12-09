from fastapi import APIRouter, Depends, HTTPException, status

from app.api.auth import require_auth
from app.dependencies import StudyTrackServiceDep
from app.features.study.tracks.service import TrackNameTakenError
from app.features.study.tracks.schemas import (
    StudyReviewNoteCreate,
    StudyReviewNoteRead,
    StudyTrackCreate,
    StudyTrackRead,
    StudyTrackSkillRead,
    StudyTrackSkillWrite,
    StudyTrackUpdate,
)

router = APIRouter(prefix="/study/tracks", tags=["study"], dependencies=[Depends(require_auth)])


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study track not found")


@router.get("", response_model=list[StudyTrackRead])
async def list_tracks(service: StudyTrackServiceDep):
    return await service.get_tracks()


@router.post("", response_model=StudyTrackRead, status_code=status.HTTP_201_CREATED)
async def create_track(data: StudyTrackCreate, service: StudyTrackServiceDep):
    try:
        return await service.create_track(data)
    except TrackNameTakenError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch("/{track_id}", response_model=StudyTrackRead)
async def update_track(track_id: int, data: StudyTrackUpdate, service: StudyTrackServiceDep):
    track = await service.update_track(track_id, data)
    if track is None:
        raise _not_found()
    return track


@router.get("/{track_id}/skills", response_model=list[StudyTrackSkillRead])
async def list_skills(track_id: int, service: StudyTrackServiceDep):
    if await service.get_track(track_id) is None:
        raise _not_found()
    return await service.get_skills(track_id)


@router.put("/{track_id}/skills", response_model=StudyTrackSkillRead)
async def set_skill(track_id: int, data: StudyTrackSkillWrite, service: StudyTrackServiceDep):
    skill = await service.set_skill(track_id, data)
    if skill is None:
        raise _not_found()
    return skill


@router.get("/{track_id}/reviews", response_model=list[StudyReviewNoteRead])
async def list_reviews(track_id: int, service: StudyTrackServiceDep, limit: int = 10):
    if await service.get_track(track_id) is None:
        raise _not_found()
    return await service.get_review_notes(track_id, limit)


@router.post("/{track_id}/reviews", response_model=StudyReviewNoteRead, status_code=status.HTTP_201_CREATED)
async def add_review(track_id: int, data: StudyReviewNoteCreate, service: StudyTrackServiceDep):
    review = await service.add_review_note(track_id, data.note)
    if review is None:
        raise _not_found()
    return review
