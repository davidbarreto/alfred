import datetime
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.tracks.repository import StudyTrackRepository
from app.features.study.tracks.schemas import (
    StudyReviewNoteRead,
    StudyTrackRead,
    StudyTrackSkillRead,
    StudyTrackCreate,
    StudyTrackSkillWrite,
    StudyTrackUpdate,
)
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

# Seeded by migration 070; the only track until a second study domain exists.
SOFTWARE_ENGINEERING_TRACK = "Software Engineering"


def review_due_names(
    tracks: list[StudyTrackRead], last_reviews: dict[int, datetime.datetime], today: datetime.date
) -> list[str]:
    """Active tracks whose last review is older than their cadence. A track never reviewed is not flagged until it has
    been around for a full cadence."""
    due = []
    for track in tracks:
        if not track.is_active:
            continue
        reference = last_reviews.get(track.id, track.created_at)
        if (today - reference.date()).days >= track.review_every_days:
            due.append(track.name)
    return due


class TrackNameTakenError(Exception):
    """A track with this name already exists."""

    def __init__(self, name: str) -> None:
        super().__init__(f"A study track named {name!r} already exists")


class StudyTrackService:

    def __init__(self, session: AsyncSession) -> None:
        self._repo = StudyTrackRepository(session)

    async def get_track(self, track_id: int) -> StudyTrackRead | None:
        orm = await self._repo.get_track(track_id)
        return StudyTrackRead.model_validate(orm) if orm else None

    async def get_track_by_name(self, name: str) -> StudyTrackRead | None:
        orm = await self._repo.get_track_by_name(name)
        if orm is None:
            logger.debug("Study track lookup: name=%r not found", name)
            return None
        return StudyTrackRead.model_validate(orm)

    async def get_tracks(self) -> list[StudyTrackRead]:
        orms = await self._repo.get_tracks()
        return [StudyTrackRead.model_validate(orm) for orm in orms]

    async def create_track(self, data: StudyTrackCreate) -> StudyTrackRead:
        name = data.name.strip()
        existing = [t for t in await self._repo.get_tracks() if t.name.lower() == name.lower()]
        if existing:
            raise TrackNameTakenError(existing[0].name)
        orm = await self._repo.add_track(data.model_dump() | {"name": name})
        logger.info("Study track created: id=%d name=%r", orm.id, orm.name)
        return StudyTrackRead.model_validate(orm)

    async def update_track(self, track_id: int, data: StudyTrackUpdate) -> StudyTrackRead | None:
        orm = await self._repo.get_track(track_id)
        if orm is None:
            return None
        changes = data.model_dump(exclude_unset=True)
        orm = await self._repo.update_track(orm, changes)
        logger.info("Study track updated: id=%d fields=%s", track_id, list(changes))
        return StudyTrackRead.model_validate(orm)

    async def get_skills(self, track_id: int) -> list[StudyTrackSkillRead]:
        return [StudyTrackSkillRead.model_validate(s) for s in await self._repo.get_skills(track_id)]

    async def set_skill(self, track_id: int, data: StudyTrackSkillWrite) -> StudyTrackSkillRead | None:
        if await self._repo.get_track(track_id) is None:
            return None
        now = datetime.datetime.now(datetime.timezone.utc)
        orm = await self._repo.upsert_skill(track_id, data.name.strip(), data.level.strip(), data.note, now)
        logger.info("Study track skill set: track_id=%d skill=%r level=%s", track_id, orm.name, orm.level)
        return StudyTrackSkillRead.model_validate(orm)

    async def add_review_note(self, track_id: int, note: str) -> StudyReviewNoteRead | None:
        if await self._repo.get_track(track_id) is None:
            return None
        orm = await self._repo.add_review_note(track_id, note)
        logger.info("Study review noted: track_id=%d", track_id)
        return StudyReviewNoteRead.model_validate(orm)

    async def get_review_notes(self, track_id: int, limit: int = 10) -> list[StudyReviewNoteRead]:
        return [StudyReviewNoteRead.model_validate(n) for n in await self._repo.get_review_notes(track_id, limit)]

    async def get_review_due(self) -> list[str]:
        tracks = await self.get_tracks()
        return review_due_names(tracks, await self._repo.get_last_review_times(), local_today())
