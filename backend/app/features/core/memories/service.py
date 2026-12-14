import logging
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.embeddings.schemas import EmbeddingCreate, EmbeddingSearchRequest
from app.features.core.embeddings.service import EmbeddingService
from app.features.core.memories.repository import MemoryRepository
from app.features.core.memories.schemas import (
    MemoryCreate,
    MemoryFilters,
    MemoryRead,
    MemorySearchResult,
    MemoryUpdate,
    MemoryUpsertResult,
)

logger = logging.getLogger(__name__)

_SOURCE_TYPE = "memory"
_MAX_SEARCH_LIMIT = 100  # the cap of EmbeddingSearchRequest.limit


class MemoryService:
    def __init__(self, session: AsyncSession, embedding_service: EmbeddingService | None = None) -> None:
        self._repo = MemoryRepository(session)
        self._embedding_service = embedding_service

    async def get(self, memory_id: int) -> MemoryRead | None:
        obj = await self._repo.get(memory_id)
        return MemoryRead.model_validate(obj) if obj else None

    async def semantic_search(
        self, query: str, filters: MemoryFilters, limit: int, threshold: float
    ) -> list[MemorySearchResult]:
        """Active, unexpired memories closest in meaning to `query`, narrowed by category and topic."""
        if not self._embedding_service:
            return []
        narrowed = filters.category is not None or filters.topic is not None
        hits = await self._embedding_service.search(
            EmbeddingSearchRequest(
                query=query,
                source_types=[_SOURCE_TYPE],
                # The embedding search knows nothing of category or topic, so fetch all it allows and filter here.
                limit=_MAX_SEARCH_LIMIT if narrowed else limit,
                threshold=threshold,
                feature="memory_search",
            )
        )
        results: list[MemorySearchResult] = []
        for hit in hits:
            memory = await self.get(hit.source_id)
            if memory is None:
                continue
            if filters.category is not None and memory.category != filters.category:
                continue
            if filters.topic is not None and memory.topic != filters.topic:
                continue
            results.append(MemorySearchResult(**memory.model_dump(), similarity=hit.similarity))
        return results[:limit]

    async def list(self, filters: MemoryFilters) -> list[MemoryRead]:
        items = await self._repo.list(filters)
        return [MemoryRead.model_validate(i) for i in items]

    async def create(self, data: MemoryCreate) -> MemoryRead:
        obj = await self._repo.create(data)
        memory = MemoryRead.model_validate(obj)
        logger.info("Memory created: id=%d category=%s", memory.id, memory.category)
        await self._embed(memory.id, memory.content)
        return memory

    async def update(self, memory_id: int, data: MemoryUpdate) -> MemoryRead | None:
        previous_content: str | None = None
        if data.content is not None:
            existing = await self._repo.get(memory_id)
            previous_content = existing.content if existing else None
        obj = await self._repo.update(memory_id, data)
        if obj is None:
            logger.debug("Memory update: id=%d not found", memory_id)
            return None
        memory = MemoryRead.model_validate(obj)
        logger.info("Memory updated: id=%d fields=%s", memory_id, list(data.model_dump(exclude_unset=True).keys()))
        if data.content is not None and data.content != previous_content:
            await self._embed(memory_id, memory.content)
        return memory

    async def delete(self, memory_id: int) -> bool:
        deleted = await self._repo.delete(memory_id)
        if not deleted:
            logger.debug("Memory delete: id=%d not found", memory_id)
            return False
        logger.info("Memory deleted: id=%d", memory_id)
        if self._embedding_service:
            try:
                await self._embedding_service.delete_by_source(_SOURCE_TYPE, memory_id)
            except Exception as exc:
                logger.warning("Memory embedding delete failed: id=%d error=%s", memory_id, type(exc).__name__)
        return True

    async def upsert(self, data: MemoryCreate, dedup_threshold: float, importance_bump: float) -> MemoryUpsertResult:
        """Create a memory, or reinforce the active one that already says the same thing.

        A near-duplicate gets its importance bumped and takes `expires_at` and `topic` when given."""
        existing = await self._find_similar(data.content, dedup_threshold)
        if existing is not None:
            changes: dict[str, float | datetime | str] = {"importance": min(1.0, existing.importance + importance_bump)}
            if data.expires_at is not None:
                changes["expires_at"] = data.expires_at
            if data.topic is not None:
                changes["topic"] = data.topic
            updated = await self.update(existing.id, MemoryUpdate(**changes))
            if updated is not None:
                return MemoryUpsertResult(memory=updated, created=False)
        return MemoryUpsertResult(memory=await self.create(data), created=True)

    async def _find_similar(self, content: str, threshold: float) -> MemoryRead | None:
        if not self._embedding_service:
            return None
        similar = await self._embedding_service.search(
            EmbeddingSearchRequest(
                query=content,
                source_types=[_SOURCE_TYPE],
                limit=1,
                threshold=threshold,
                feature="memory_dedup",
            )
        )
        return await self.get(similar[0].source_id) if similar else None

    async def _embed(self, memory_id: int, content: str) -> None:
        """Awaited, not backgrounded: the next `upsert` in a batch has to find this memory.

        The embedding is a derived index and the row is already committed, so a failure is only logged."""
        if not self._embedding_service:
            return
        try:
            await self._embedding_service.embed(
                EmbeddingCreate(source_type=_SOURCE_TYPE, source_id=memory_id, content=content)
            )
        except Exception as exc:
            logger.error("Memory embedding failed: id=%d error=%s", memory_id, type(exc).__name__)
