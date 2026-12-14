from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.features.core.memories.schemas import (
    MemoryCreate,
    MemoryFilters,
    MemoryRead,
    MemoryUpdate,
)
from app.features.core.memories.service import MemoryService


def _make_memory_orm(**kwargs):
    m = MagicMock()
    m.id = kwargs.get("id", 1)
    m.category = kwargs.get("category", "fact")
    m.content = kwargs.get("content", "Paris is the capital of France")
    m.topic = kwargs.get("topic", None)
    m.importance = kwargs.get("importance", 0.8)
    m.confidence = kwargs.get("confidence", 1.0)
    m.active = kwargs.get("active", True)
    m.expires_at = kwargs.get("expires_at", None)
    m.extra_metadata = kwargs.get("extra_metadata", None)
    m.origin_message_id = kwargs.get("origin_message_id", None)
    m.created_at = kwargs.get("created_at", datetime(2026, 1, 1))
    m.updated_at = kwargs.get("updated_at", datetime(2026, 1, 1))
    return m


@pytest.fixture
def service():
    svc = MemoryService.__new__(MemoryService)
    svc._repo = AsyncMock()
    svc._embedding_service = AsyncMock()
    svc._embedding_service.search.return_value = []
    return svc


class TestGet:
    async def test_returns_memory_read_when_found(self, service):
        service._repo.get.return_value = _make_memory_orm()
        result = await service.get(1)
        assert isinstance(result, MemoryRead)
        assert result.id == 1
        assert result.category == "fact"

    async def test_returns_none_when_not_found(self, service):
        service._repo.get.return_value = None
        assert await service.get(999) is None


class TestList:
    async def test_returns_list_of_memory_reads(self, service):
        service._repo.list.return_value = [_make_memory_orm(id=i) for i in range(3)]
        result = await service.list(MemoryFilters())
        assert len(result) == 3
        assert all(isinstance(m, MemoryRead) for m in result)

    async def test_empty_list(self, service):
        service._repo.list.return_value = []
        assert await service.list(MemoryFilters()) == []

    async def test_passes_filters_to_repo(self, service):
        service._repo.list.return_value = []
        filters = MemoryFilters(category="fact", active=True)
        await service.list(filters)
        service._repo.list.assert_called_once_with(filters)


class TestCreate:
    async def test_returns_memory_read(self, service):
        service._repo.create.return_value = _make_memory_orm(content="test memory")
        data = MemoryCreate(category="fact", content="test memory")
        result = await service.create(data)
        assert isinstance(result, MemoryRead)
        assert result.content == "test memory"


class TestUpdate:
    async def test_returns_memory_read_when_found(self, service):
        service._repo.update.return_value = _make_memory_orm(active=False)
        result = await service.update(1, MemoryUpdate(active=False))
        assert isinstance(result, MemoryRead)
        assert result.active is False

    async def test_returns_none_when_not_found(self, service):
        service._repo.update.return_value = None
        assert await service.update(999, MemoryUpdate(content="x")) is None


class TestDelete:
    async def test_returns_true_when_deleted(self, service):
        service._repo.delete.return_value = True
        assert await service.delete(1) is True

    async def test_returns_false_when_not_found(self, service):
        service._repo.delete.return_value = False
        assert await service.delete(999) is False


def _similar(source_id: int) -> MagicMock:
    return MagicMock(source_id=source_id)


class TestEmbeddingIndex:
    async def test_create_embeds_the_content(self, service):
        service._repo.create.return_value = _make_memory_orm(id=4, content="likes tea")

        await service.create(MemoryCreate(category="preference", content="likes tea"))

        data = service._embedding_service.embed.await_args.args[0]
        assert (data.source_type, data.source_id, data.content) == ("memory", 4, "likes tea")

    async def test_create_survives_an_embedding_failure(self, service):
        service._repo.create.return_value = _make_memory_orm()
        service._embedding_service.embed.side_effect = RuntimeError("model missing")

        result = await service.create(MemoryCreate(category="fact", content="x"))

        assert result.id == 1

    async def test_update_of_content_re_embeds(self, service):
        service._repo.get.return_value = _make_memory_orm(content="old")
        service._repo.update.return_value = _make_memory_orm(content="new")

        await service.update(1, MemoryUpdate(content="new"))

        assert service._embedding_service.embed.await_args.args[0].content == "new"

    async def test_update_with_the_same_content_does_not_re_embed(self, service):
        service._repo.get.return_value = _make_memory_orm(content="same")
        service._repo.update.return_value = _make_memory_orm(content="same")

        await service.update(1, MemoryUpdate(content="same"))

        service._embedding_service.embed.assert_not_called()

    async def test_update_of_importance_does_not_re_embed(self, service):
        service._repo.update.return_value = _make_memory_orm()

        await service.update(1, MemoryUpdate(importance=0.2))

        service._embedding_service.embed.assert_not_called()

    async def test_delete_removes_the_embedding(self, service):
        service._repo.delete.return_value = True

        await service.delete(3)

        service._embedding_service.delete_by_source.assert_awaited_once_with("memory", 3)

    async def test_delete_of_a_missing_memory_leaves_embeddings_alone(self, service):
        service._repo.delete.return_value = False

        await service.delete(3)

        service._embedding_service.delete_by_source.assert_not_called()


class TestUpsert:
    async def test_creates_and_embeds_when_nothing_is_similar(self, service):
        service._repo.create.return_value = _make_memory_orm(id=8)

        result = await service.upsert(MemoryCreate(category="fact", content="x"), 0.85, 0.1)

        assert (result.created, result.memory.id) == (True, 8)
        request = service._embedding_service.search.await_args.args[0]
        assert (request.source_types, request.limit, request.threshold) == (["memory"], 1, 0.85)
        service._embedding_service.embed.assert_awaited_once()

    async def test_near_duplicate_bumps_importance_and_creates_no_row(self, service):
        service._embedding_service.search.return_value = [_similar(5)]
        service._repo.get.return_value = _make_memory_orm(id=5, importance=0.6)
        service._repo.update.return_value = _make_memory_orm(id=5, importance=0.7)

        result = await service.upsert(MemoryCreate(category="fact", content="x"), 0.85, 0.1)

        assert (result.created, result.memory.id) == (False, 5)
        service._repo.create.assert_not_called()
        changes = service._repo.update.await_args.args[1].model_dump(exclude_unset=True)
        assert changes == {"importance": pytest.approx(0.7)}

    async def test_bumped_importance_is_capped_at_1(self, service):
        service._embedding_service.search.return_value = [_similar(5)]
        service._repo.get.return_value = _make_memory_orm(id=5, importance=0.95)
        service._repo.update.return_value = _make_memory_orm(id=5, importance=1.0)

        await service.upsert(MemoryCreate(category="fact", content="x"), 0.85, 0.1)

        assert service._repo.update.await_args.args[1].importance == pytest.approx(1.0)

    async def test_near_duplicate_takes_a_given_expiry(self, service):
        expires_at = datetime(2027, 1, 1, tzinfo=timezone.utc)
        service._embedding_service.search.return_value = [_similar(5)]
        service._repo.get.return_value = _make_memory_orm(id=5)
        service._repo.update.return_value = _make_memory_orm(id=5, expires_at=expires_at)

        await service.upsert(MemoryCreate(category="fact", content="x", expires_at=expires_at), 0.85, 0.1)

        assert service._repo.update.await_args.args[1].expires_at == expires_at

    async def test_near_duplicate_takes_a_given_topic(self, service):
        service._embedding_service.search.return_value = [_similar(5)]
        service._repo.get.return_value = _make_memory_orm(id=5)
        service._repo.update.return_value = _make_memory_orm(id=5, topic="home")

        await service.upsert(MemoryCreate(category="fact", content="x", topic="home"), 0.85, 0.1)

        assert service._repo.update.await_args.args[1].topic == "home"


class TestSemanticSearch:
    @staticmethod
    def _store(service, *topics):
        service._embedding_service.search.return_value = [
            MagicMock(source_id=i, similarity=0.9 - i / 100) for i in range(1, len(topics) + 1)
        ]
        service._repo.get.side_effect = lambda memory_id: _make_memory_orm(id=memory_id, topic=topics[memory_id - 1])

    async def test_searches_only_memories_and_keeps_the_similarity(self, service):
        self._store(service, None, None)

        results = await service.semantic_search("plants", MemoryFilters(), limit=5, threshold=0.4)

        request = service._embedding_service.search.await_args.args[0]
        assert (request.source_types, request.limit, request.threshold) == (["memory"], 5, 0.4)
        assert [(r.id, r.similarity) for r in results] == [(1, 0.89), (2, 0.88)]

    async def test_narrows_by_topic_before_applying_the_limit(self, service):
        self._store(service, "work", "home", "home")

        results = await service.semantic_search("plants", MemoryFilters(topic="home"), limit=1, threshold=0.4)

        assert service._embedding_service.search.await_args.args[0].limit == 100
        assert [r.id for r in results] == [2]


class TestTopicNormalisation:
    def test_trimmed_and_lowercased(self):
        assert MemoryCreate(category="fact", content="x", topic="  Home ").topic == "home"
        assert MemoryUpdate(topic="PLANNING").topic == "planning"
        assert MemoryFilters(topic=" Home ").topic == "home"

    def test_blank_means_no_topic(self):
        assert MemoryCreate(category="fact", content="x", topic="   ").topic is None

    def test_explicit_null_clears_the_topic_on_update(self):
        assert MemoryUpdate(topic=None).model_dump(exclude_unset=True) == {"topic": None}

    def test_longer_than_the_column_is_rejected(self):
        with pytest.raises(ValueError):
            MemoryCreate(category="fact", content="x", topic="x" * 51)
