from __future__ import annotations

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.core.embeddings.tables import Embedding
from app.features.core.memories.tables import Memory


class EmbeddingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, embedding_id: int) -> Embedding | None:
        result = await self._session.execute(
            select(Embedding).where(Embedding.id == embedding_id)
        )
        return result.scalars().first()

    async def get_by_source(self, source_type: str, source_id: int) -> Embedding | None:
        result = await self._session.execute(
            select(Embedding).where(
                Embedding.source_type == source_type,
                Embedding.source_id == source_id,
            )
        )
        return result.scalars().first()

    async def upsert(
        self,
        source_type: str,
        source_id: int,
        content: str,
        vector: list[float],
        model: str,
        dimensions: int,
        refresh: bool = True,
    ) -> Embedding:
        """Insert or update the embedding for a source. Pass `refresh=False` when the returned
        row is discarded: refresh() raises if the row was deleted after the commit."""
        existing = await self.get_by_source(source_type, source_id)
        if existing is not None:
            existing.content = content
            existing.embedding = vector
            existing.model = model
            existing.dimensions = dimensions
            await self._session.commit()
            if refresh:
                await self._session.refresh(existing)
            return existing

        embedding = Embedding(
            source_type=source_type,
            source_id=source_id,
            content=content,
            embedding=vector,
            model=model,
            dimensions=dimensions,
        )
        self._session.add(embedding)
        await self._session.commit()
        if refresh:
            await self._session.refresh(embedding)
        return embedding

    async def get_many(
        self,
        source_type: str | None = None,
        q: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> list[Embedding]:
        query = select(Embedding).order_by(Embedding.embedded_at.desc())
        if source_type:
            query = query.where(Embedding.source_type == source_type)
        if q:
            query = query.where(Embedding.content.ilike(f"%{q}%"))
        query = query.offset(skip).limit(limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def search(
        self,
        query_vector: list[float],
        source_types: list[str] | None,
        limit: int,
        threshold: float,
    ) -> list[tuple[Embedding, float]]:
        distance_col = Embedding.embedding.cosine_distance(query_vector)
        query = select(Embedding, (1 - distance_col).label("similarity")).where(
            distance_col <= (1 - threshold)
        )
        if source_types:
            query = query.where(Embedding.source_type.in_(source_types))
        query = (
            query
            .outerjoin(Memory, and_(Embedding.source_type == "memory", Embedding.source_id == Memory.id))
            .where(
                or_(
                    Embedding.source_type != "memory",
                    and_(
                        Memory.active.is_(True),
                        or_(Memory.expires_at.is_(None), Memory.expires_at > func.now()),
                    ),
                )
            )
            .order_by(distance_col)
            .limit(limit)
        )

        result = await self._session.execute(query)
        return [(row.Embedding, row.similarity) for row in result]

    async def get_distinct_source_types(self) -> list[str]:
        result = await self._session.execute(
            select(Embedding.source_type).distinct().order_by(Embedding.source_type)
        )
        return list(result.scalars().all())

    async def delete_missing(self, source_type: str, keep_source_ids: list[int]) -> int:
        """Drop the embeddings of this source type whose source id is not in the list; returns how many."""
        result = await self._session.execute(
            delete(Embedding).where(Embedding.source_type == source_type, Embedding.source_id.not_in(keep_source_ids))
        )
        await self._session.commit()
        return result.rowcount or 0

    async def delete(self, embedding_id: int) -> bool:
        embedding = await self.get(embedding_id)
        if embedding is None:
            return False
        await self._session.delete(embedding)
        await self._session.commit()
        return True
