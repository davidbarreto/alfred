import io
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.features.study.plans.repository import PlanHasLogsError
from app.features.study.plans.schemas import StudyPlanItemRead, score_source
from app.features.study.plans.service import StudyPlanService
from app.features.study.scores.formats import ALPHATEX, MAX_SCORE_BYTES, ScoreValidationError, check_score
from app.features.study.scores.service import ScoreContent, StudyScoreService, delete_score_files
from app.features.study.units.service import StudyUnitService

AUTH = {"Authorization": "Bearer test-api-token"}

_GP5 = bytes([24]) + b"FICHIER GUITAR PRO v5.00" + b"\x00" * 40
_MUSICXML = b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE score-partwise>\n<score-partwise version="4.0"></score-partwise>'
_ALPHATEX = b'\\title "Synthetic lick"\n.\n:8 5.3 7.3 5.2 8.2 |\n'


def _zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("Content/score.gpif", "<GPIF/>")
    return buffer.getvalue()


class TestFormats:
    @pytest.mark.parametrize(("name", "data", "ext"), [
        ("lick.gp5", _GP5, "gp5"), ("lick.GP4", _GP5, "gp4"), ("song.gp", _zip(), "gp"), ("song.mxl", _zip(), "mxl"),
        ("song.gpx", b"BCFZ" + b"\x00" * 20, "gpx"), ("song.musicxml", _MUSICXML, "musicxml"),
        ("song.xml", b"\xef\xbb\xbf" + _MUSICXML, "xml"), ("lick.alphatex", _ALPHATEX, "alphatex"),
    ])
    def test_accepts(self, name, data, ext):
        assert check_score(name, data) == ext

    @pytest.mark.parametrize(("name", "data"), [
        ("song.pdf", b"%PDF-1.7"),
        ("noextension", _GP5),
        ("song.gp5", b"PK\x03\x04 not a gp5"),
        ("song.gp", _GP5),
        ("song.xml", b"<html><body>hello</body></html>"),
        ("lick.alphatex", b"\x00\x01\x02"),
        ("lick.alphatex", b""),
        ("song.gp5", b"\x18FICHIER GUITAR PRO" + b"\x00" * MAX_SCORE_BYTES),
    ])
    def test_refuses(self, name, data):
        with pytest.raises(ScoreValidationError):
            check_score(name, data)


class TestScoreSource:
    def test_first_match_wins(self):
        both = "```alphatex\n:4 5.6\n```\n```theory\nkind: scale\n```"
        assert score_source("study/scores/1.gp5", both) == "file"
        assert score_source(None, both) == "alphatex"
        assert score_source(None, "```theory\nkind: scale\n```") == "theory"
        assert score_source(None, "just text") is None


def _item(**kwargs):
    values = dict(
        id=5, plan_id=1, unit_id=None, role=None, kind="drill", description="Lick", url=None, material=None,
        position=0, minutes=10, cadence_rule="FREQ=DAILY", objective=None, target=None, target_unit=None,
        comparator=None, objective_reached_at=None, due_at=None, last_review_at=None, repetitions=0, lapses=0,
        snoozed_until=None, retired_at=None, score_file=None, source_type="manual", source_id=None, reason=None,
    )
    return SimpleNamespace(**(values | kwargs))


@pytest.fixture
def service():
    svc = StudyScoreService(session=AsyncMock(), storage=AsyncMock())
    svc._items = AsyncMock()
    svc._items.update_item.side_effect = lambda item, changes: SimpleNamespace(**(vars(item) | changes))
    return svc


class TestScoreService:
    async def test_upload_saves_and_replaces_an_older_format(self, service):
        service._items.get_item.return_value = _item(score_file="study/scores/5.gp5")
        result = await service.set_score(5, "lick.alphatex", _ALPHATEX)
        service._storage.save.assert_awaited_once_with(_ALPHATEX, "study/scores/5.alphatex")
        service._storage.delete.assert_awaited_once_with("study/scores/5.gp5")
        assert result.score == "file"

    async def test_same_path_is_not_deleted(self, service):
        service._items.get_item.return_value = _item(score_file="study/scores/5.alphatex")
        await service.set_score(5, "lick.alphatex", _ALPHATEX)
        service._storage.delete.assert_not_called()

    async def test_bad_upload_writes_nothing(self, service):
        service._items.get_item.return_value = _item()
        with pytest.raises(ScoreValidationError):
            await service.set_score(5, "lick.pdf", b"%PDF")
        service._storage.save.assert_not_called()

    async def test_unknown_item(self, service):
        service._items.get_item.return_value = None
        assert await service.set_score(5, "lick.alphatex", _ALPHATEX) is None
        assert await service.remove_score(5) is None
        assert await service.read_score(5) is None

    async def test_remove_deletes_the_file(self, service):
        service._items.get_item.return_value = _item(score_file="study/scores/5.gp5")
        result = await service.remove_score(5)
        service._storage.delete.assert_awaited_once_with("study/scores/5.gp5")
        assert result.score is None

    async def test_read_prefers_the_file(self, service):
        service._items.get_item.return_value = _item(score_file="study/scores/5.gp5", material="```alphatex\n:4 5.6\n```")
        service._storage.read.return_value = _GP5
        score = await service.read_score(5)
        assert score.format.name == "gp" and score.data == _GP5

    async def test_read_falls_back_to_the_alphatex_block(self, service):
        service._items.get_item.return_value = _item(material="Slowly.\n```alphatex\n:4 5.6 |\n```")
        score = await service.read_score(5)
        assert score.format.name == "alphatex" and score.data == b":4 5.6 |\n"

    async def test_read_renders_the_theory_block(self, service):
        service._items.get_item.return_value = _item(material="```theory\nkind: chromatic\npattern: 1234\nposition: 1\n```")
        score = await service.read_score(5)
        assert score.format.name == "alphatex" and score.data.startswith(b"\\title")

    async def test_no_score(self, service):
        service._items.get_item.return_value = _item(material="```theory\nkind: song\n```")
        assert await service.read_score(5) is None

    async def test_delete_score_files_skips_empty_paths_and_missing_storage(self):
        storage = AsyncMock()
        await delete_score_files(storage, ["study/scores/1.gp5", None])
        storage.delete.assert_awaited_once_with("study/scores/1.gp5")
        await delete_score_files(None, ["study/scores/1.gp5"])


class TestDeletesTakeTheFiles:
    async def test_deleting_a_plan_deletes_its_score_files(self):
        storage = AsyncMock()
        svc = StudyPlanService(session=AsyncMock(), scores=storage)
        svc._repo = AsyncMock()
        svc._repo.get_plan.return_value = SimpleNamespace(items=[_item(score_file="study/scores/5.gp5"), _item(id=6)])
        svc._repo.delete_plan.return_value = True
        await svc.delete_plan(1)
        storage.delete.assert_awaited_once_with("study/scores/5.gp5")

    async def test_a_refused_plan_delete_keeps_the_files(self):
        from app.features.study.plans.repository import PlanHasLogsError
        storage = AsyncMock()
        svc = StudyPlanService(session=AsyncMock(), scores=storage)
        svc._repo = AsyncMock()
        svc._repo.get_plan.return_value = SimpleNamespace(items=[_item(score_file="study/scores/5.gp5")])
        svc._repo.delete_plan.side_effect = PlanHasLogsError()
        with pytest.raises(PlanHasLogsError):
            await svc.delete_plan(1)
        storage.delete.assert_not_called()

    async def test_deleting_a_unit_deletes_its_items_score_files(self):
        storage = AsyncMock()
        svc = StudyUnitService(session=AsyncMock(), scores=storage)
        svc._repo = AsyncMock()
        svc._plans = AsyncMock()
        svc._repo.get_unit.return_value = SimpleNamespace(id=3, plan_id=1, status="locked")
        svc._plans.get_plan.return_value = SimpleNamespace(items=[
            _item(unit_id=3, score_file="study/scores/5.gp5"), _item(id=6, unit_id=4, score_file="study/scores/6.gp5"),
        ])
        assert await svc.delete_unit(3) is True
        storage.delete.assert_awaited_once_with("study/scores/5.gp5")


@pytest.fixture
def client():
    from app.dependencies import get_study_score_service
    from app.main import app
    score_service = AsyncMock()
    app.dependency_overrides[get_study_score_service] = lambda: score_service
    yield TestClient(app), score_service
    app.dependency_overrides.clear()


class TestScoreRoutes:
    def test_upload(self, client):
        http, service = client
        service.set_score.return_value = StudyPlanItemRead.model_validate(_item(score_file="study/scores/5.alphatex"))
        response = http.put("/study/items/5/score", files={"file": ("lick.alphatex", _ALPHATEX)}, headers=AUTH)
        assert response.status_code == 200 and response.json()["score"] == "file"
        assert service.set_score.await_args.args == (5, "lick.alphatex", _ALPHATEX)

    def test_bad_upload_is_422(self, client):
        http, service = client
        service.set_score.side_effect = ScoreValidationError("not a score")
        response = http.put("/study/items/5/score", files={"file": ("x.pdf", b"%PDF")}, headers=AUTH)
        assert response.status_code == 422 and response.json()["detail"] == "not a score"

    def test_get_sends_the_format_header(self, client):
        http, service = client
        service.read_score.return_value = ScoreContent(ALPHATEX, _ALPHATEX)
        response = http.get("/study/items/5/score", headers=AUTH)
        assert response.status_code == 200 and response.headers["x-score-format"] == "alphatex"
        assert response.content == _ALPHATEX

    def test_no_score_is_404(self, client):
        http, service = client
        service.read_score.return_value = None
        assert http.get("/study/items/5/score", headers=AUTH).status_code == 404

    def test_remove(self, client):
        http, service = client
        service.remove_score.return_value = StudyPlanItemRead.model_validate(_item())
        assert http.delete("/study/items/5/score", headers=AUTH).status_code == 200
        service.remove_score.return_value = None
        assert http.delete("/study/items/5/score", headers=AUTH).status_code == 404
