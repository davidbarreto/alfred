from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from freezegun import freeze_time

from app.assistant.commands.handlers.memory import handle_memory
from app.assistant.commands.resolver import _resolve_fragment
from app.features.core.memories.schemas import MemoryRead, MemoryUpsertResult
from app.shared.utils.timezone import local_timezone


def _memory(**overrides) -> MemoryRead:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    fields = {
        "id": 7, "category": "fact", "content": "Has a balcony", "topic": "home",
        "importance": 0.5, "confidence": 1.0, "active": True, "created_at": now, "updated_at": now,
    }
    return MemoryRead(**{**fields, **overrides})


@pytest.fixture
def mock_service():
    service = AsyncMock()
    service.list = AsyncMock(return_value=[])
    service.semantic_search = AsyncMock(return_value=[])
    service.upsert = AsyncMock(return_value=MemoryUpsertResult(memory=_memory(), created=True))
    service.update = AsyncMock(return_value=_memory())
    return service


async def _status_of(command, arguments, service) -> int:
    with pytest.raises(HTTPException) as exc_info:
        await handle_memory(command, arguments, service)
    return exc_info.value.status_code


class TestHandleMemoryList:
    async def test_lists_active_memories_by_default(self, mock_service):
        await handle_memory("list", {}, mock_service)

        filters = mock_service.list.call_args.args[0]
        assert (filters.category, filters.topic, filters.active, filters.q) == (None, None, True, None)

    async def test_lists_forgotten_memories_of_a_topic(self, mock_service):
        await handle_memory("list", {"active": "false", "topic": " Home "}, mock_service)

        filters = mock_service.list.call_args.args[0]
        assert (filters.topic, filters.active) == ("home", False)


class TestHandleMemorySearch:
    async def test_search_passes_query_as_q(self, mock_service):
        await handle_memory("search", {"query": "birthday", "topic": "family"}, mock_service)

        filters = mock_service.list.call_args.args[0]
        assert (filters.q, filters.topic) == ("birthday", "family")
        mock_service.semantic_search.assert_not_called()

    async def test_semantic_search_uses_the_recall_tuning(self, mock_service):
        chat_settings = AsyncMock()
        chat_settings.get.return_value.recall_limit = 3
        chat_settings.get.return_value.recall_threshold = 0.4

        await handle_memory(
            "search", {"query": "plants", "semantic": "true", "topic": "home"}, mock_service, chat_settings
        )

        query, filters = mock_service.semantic_search.call_args.args
        assert (query, filters.topic, filters.q) == ("plants", "home", None)
        assert mock_service.semantic_search.call_args.kwargs == {"limit": 3, "threshold": 0.4}
        mock_service.list.assert_not_called()

    async def test_search_requires_query(self, mock_service):
        assert await _status_of("search", {}, mock_service) == 400


class TestHandleMemoryAdd:
    async def test_adds_through_upsert_and_reports_created(self, mock_service):
        result = await handle_memory(
            "add", {"category": "fact", "content": " Has a balcony ", "topic": "Home", "importance": "0.8"},
            mock_service,
        )

        data = mock_service.upsert.call_args.args[0]
        assert (data.content, data.topic, data.importance, data.expires_at) == ("Has a balcony", "home", 0.8, None)
        assert result["created"] is True
        assert result["memory"]["id"] == 7

    async def test_reports_a_reinforced_memory(self, mock_service):
        mock_service.upsert.return_value = MemoryUpsertResult(memory=_memory(), created=False)

        result = await handle_memory("add", {"category": "fact", "content": "Has a balcony"}, mock_service)

        assert result["created"] is False

    @freeze_time("2026-03-10 12:00:00")
    async def test_expires_days_counts_from_now(self, mock_service):
        await handle_memory("add", {"category": "fact", "content": "Away", "expires_days": "2"}, mock_service)

        assert mock_service.upsert.call_args.args[0].expires_at == datetime(2026, 3, 12, 12, tzinfo=timezone.utc)

    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("2026-03-20", datetime(2026, 3, 21)),
            ("2026-03-20T18:30", datetime(2026, 3, 20, 18, 30)),
        ],
    )
    async def test_expires_at_is_local_time(self, mock_service, raw, expected):
        await handle_memory("add", {"category": "fact", "content": "Away", "expires_at": raw}, mock_service)

        assert mock_service.upsert.call_args.args[0].expires_at == expected.replace(tzinfo=local_timezone())

    @pytest.mark.parametrize(
        "arguments",
        [
            {"category": "fact"},
            {"content": "Has a balcony"},
            {"category": "nope", "content": "x"},
            {"category": "fact", "content": "x", "importance": "2"},
            {"category": "fact", "content": "x", "expires_at": "soon"},
            {"category": "fact", "content": "x", "expires_days": "0"},
            {"category": "fact", "content": "x", "expires_days": "1", "expires_at": "2026-03-20"},
        ],
    )
    async def test_bad_input_is_400(self, mock_service, arguments):
        assert await _status_of("add", arguments, mock_service) == 400
        mock_service.upsert.assert_not_called()


class TestHandleMemoryUpdate:
    async def test_changes_only_the_given_fields(self, mock_service):
        await handle_memory("update", {"id": "7", "content": "Has two balconies", "active": "true"}, mock_service)

        memory_id, changes = mock_service.update.call_args.args
        assert memory_id == 7
        assert changes.model_dump(exclude_unset=True) == {"content": "Has two balconies", "active": True}

    async def test_clears_topic_and_expiry(self, mock_service):
        await handle_memory("update", {"id": "7", "topic": "", "expires_at": "none"}, mock_service)

        changes = mock_service.update.call_args.args[1]
        assert changes.model_dump(exclude_unset=True) == {"topic": None, "expires_at": None}

    @pytest.mark.parametrize("arguments", [{"id": "7"}, {"content": "x"}, {"id": "7", "content": " "}])
    async def test_bad_input_is_400(self, mock_service, arguments):
        assert await _status_of("update", arguments, mock_service) == 400
        mock_service.update.assert_not_called()

    async def test_missing_memory_is_404(self, mock_service):
        mock_service.update.return_value = None

        assert await _status_of("update", {"id": "99", "topic": "home"}, mock_service) == 404


class TestHandleMemoryForget:
    async def test_deactivates_and_never_deletes(self, mock_service):
        await handle_memory("forget", {"id": "7"}, mock_service)

        memory_id, changes = mock_service.update.call_args.args
        assert memory_id == 7
        assert changes.model_dump(exclude_unset=True) == {"active": False}
        mock_service.delete.assert_not_called()

    async def test_missing_memory_is_404(self, mock_service):
        mock_service.update.return_value = None

        assert await _status_of("forget", {"id": "99"}, mock_service) == 404


class TestMemoryResolver:
    def test_typed_memory_text_is_kept_as_written(self):
        detail = _resolve_fragment("/memoryadd", "fact Moved in on 3 March 2024, urgent repairs done".split())

        assert detail.args == {"category": "fact", "content": "Moved in on 3 March 2024, urgent repairs done"}


class TestHandleMemoryUnknown:
    async def test_raises_400_for_unknown_command(self, mock_service):
        assert await _status_of("delete", {}, mock_service) == 400
