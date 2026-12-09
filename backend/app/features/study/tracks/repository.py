import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.study.tracks.tables import StudyReviewNote, StudyTrack, StudyTrackSkill


class StudyTrackRepository:

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_track(self, track_id: int) -> StudyTrack | None:
        result = await self._session.execute(select(StudyTrack).where(StudyTrack.id == track_id))
        return result.scalars().first()

    async def get_track_by_name(self, name: str) -> StudyTrack | None:
        result = await self._session.execute(select(StudyTrack).where(StudyTrack.name == name))
        return result.scalars().first()

    async def get_tracks(self) -> list[StudyTrack]:
        result = await self._session.execute(select(StudyTrack).order_by(StudyTrack.name))
        return list(result.scalars().all())

    async def add_track(self, fields: dict) -> StudyTrack:
        track = StudyTrack(is_active=True, **fields)
        self._session.add(track)
        await self._session.commit()
        await self._session.refresh(track)
        return track

    async def update_track(self, track: StudyTrack, changes: dict) -> StudyTrack:
        for name, value in changes.items():
            setattr(track, name, value)
        await self._session.commit()
        await self._session.refresh(track)
        return track

    async def get_skills(self, track_id: int) -> list[StudyTrackSkill]:
        result = await self._session.execute(
            select(StudyTrackSkill).where(StudyTrackSkill.track_id == track_id).order_by(StudyTrackSkill.name)
        )
        return list(result.scalars().all())

    async def upsert_skill(
        self, track_id: int, name: str, level: str, note: str | None, assessed_at: datetime.datetime
    ) -> StudyTrackSkill:
        result = await self._session.execute(
            select(StudyTrackSkill).where(StudyTrackSkill.track_id == track_id, StudyTrackSkill.name == name)
        )
        skill = result.scalars().first()
        if skill is None:
            skill = StudyTrackSkill(track_id=track_id, name=name, level=level, note=note, assessed_at=assessed_at)
            self._session.add(skill)
        else:
            skill.level, skill.note, skill.assessed_at = level, note, assessed_at
        await self._session.commit()
        await self._session.refresh(skill)
        return skill

    async def add_review_note(self, track_id: int, note: str) -> StudyReviewNote:
        row = StudyReviewNote(track_id=track_id, note=note)
        self._session.add(row)
        await self._session.commit()
        await self._session.refresh(row)
        return row

    async def get_review_notes(self, track_id: int, limit: int = 10) -> list[StudyReviewNote]:
        result = await self._session.execute(
            select(StudyReviewNote)
            .where(StudyReviewNote.track_id == track_id)
            .order_by(StudyReviewNote.reviewed_at.desc(), StudyReviewNote.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_last_review_times(self) -> dict[int, datetime.datetime]:
        """Latest review time per track that has one."""
        notes = await self._session.execute(
            select(StudyReviewNote.track_id, StudyReviewNote.reviewed_at).order_by(StudyReviewNote.reviewed_at)
        )
        return dict(notes.all())
