from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.features.study.tracks.schemas import StudyTrackCreate, StudyTrackRead, StudyTrackSkillWrite, StudyTrackUpdate
from app.features.study.tracks.service import StudyTrackService, TrackNameTakenError, review_due_names

_CREATED = datetime(2026, 11, 1, tzinfo=timezone.utc)


def _track(track_id=1, name="Guitar", active=True, every=7) -> StudyTrackRead:
    return StudyTrackRead(
        id=track_id, name=name, description=None, is_active=active, weekly_minutes=None, review_every_days=every,
        level_scale=None, paused_until=None, created_at=_CREATED, updated_at=_CREATED,
    )


class TestReviewDue:
    def test_due_when_the_last_review_is_older_than_the_cadence(self):
        last = {1: datetime(2026, 12, 1, tzinfo=timezone.utc)}
        assert review_due_names([_track()], last, date(2026, 12, 9)) == ["Guitar"]

    def test_not_due_inside_the_cadence(self):
        last = {1: datetime(2026, 12, 5, tzinfo=timezone.utc)}
        assert review_due_names([_track()], last, date(2026, 12, 9)) == []

    def test_a_never_reviewed_track_counts_from_its_creation(self):
        assert review_due_names([_track()], {}, date(2026, 11, 5)) == []
        assert review_due_names([_track()], {}, date(2026, 11, 20)) == ["Guitar"]

    def test_inactive_tracks_are_never_due(self):
        assert review_due_names([_track(active=False)], {}, date(2027, 1, 1)) == []


@pytest.fixture
def service():
    svc = StudyTrackService(session=AsyncMock())
    svc._repo = AsyncMock()
    return svc


def _orm(**kwargs):
    row = MagicMock()
    for name, value in _track().model_dump().items():
        setattr(row, name, value)
    for name, value in kwargs.items():
        setattr(row, name, value)
    return row


class TestTracks:
    async def test_update_applies_only_the_fields_sent(self, service):
        service._repo.get_track.return_value = _orm()
        service._repo.update_track.return_value = _orm(weekly_minutes=120)

        result = await service.update_track(1, StudyTrackUpdate(weekly_minutes=120))

        assert service._repo.update_track.call_args.args[1] == {"weekly_minutes": 120}
        assert result.weekly_minutes == 120

    async def test_update_can_resume_a_paused_track(self, service):
        service._repo.get_track.return_value = _orm()
        service._repo.update_track.return_value = _orm()
        await service.update_track(1, StudyTrackUpdate(paused_until=None))
        assert service._repo.update_track.call_args.args[1] == {"paused_until": None}

    async def test_update_missing_track(self, service):
        service._repo.get_track.return_value = None
        assert await service.update_track(9, StudyTrackUpdate()) is None

    async def test_set_skill_trims_and_stamps_the_assessment(self, service):
        service._repo.get_track.return_value = _orm()
        service._repo.upsert_skill.return_value = SimpleNamespace(
            id=1, track_id=1, name="Picking", level="5", assessed_at=_CREATED, note=None
        )

        await service.set_skill(1, StudyTrackSkillWrite(name=" Picking ", level="5"))

        args = service._repo.upsert_skill.call_args.args
        assert args[:3] == (1, "Picking", "5") and args[4] is not None

    async def test_review_note_for_missing_track(self, service):
        service._repo.get_track.return_value = None
        assert await service.add_review_note(9, "ok") is None


class TestCreateTrack:
    async def test_creates_with_a_trimmed_name(self, service):
        service._repo.get_tracks.return_value = []
        orm = MagicMock()
        for name, value in _track(4, "Guitar").model_dump().items():
            setattr(orm, name, value)
        service._repo.add_track.return_value = orm
        result = await service.create_track(StudyTrackCreate(name="  Guitar ", weekly_minutes=210, level_scale="grade"))
        fields = service._repo.add_track.await_args.args[0]
        assert fields["name"] == "Guitar" and fields["weekly_minutes"] == 210 and fields["review_every_days"] == 7
        assert result.id == 4

    async def test_a_taken_name_is_refused_case_insensitively(self, service):
        service._repo.get_tracks.return_value = [SimpleNamespace(name="Guitar")]
        with pytest.raises(TrackNameTakenError):
            await service.create_track(StudyTrackCreate(name="guitar"))
        service._repo.add_track.assert_not_called()
