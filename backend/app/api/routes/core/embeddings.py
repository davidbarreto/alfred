import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.api.auth import require_auth
from app.dependencies import DbSessionDep, EmbeddingServiceDep
from app.features.core.embeddings.schemas import (
    EmbeddingCreate,
    EmbeddingRead,
    EmbeddingSearchRequest,
    EmbeddingSearchResult,
)
from app.features.core.memories.repository import MemoryRepository
from app.features.core.memories.schemas import MemoryFilters
from app.features.organizer.notes.repository import NoteRepository
from app.features.organizer.notes.schemas import NoteFilters
from app.features.organizer.notes.service import _has_distinct_title, _note_embed_content
from app.features.organizer.tasks.repository import TaskRepository
from app.features.organizer.tasks.schemas import TaskFilters

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/core/embeddings", tags=["core"], dependencies=[Depends(require_auth)])


class BackfillResponse(BaseModel):
    notes_embedded: int
    note_titles_embedded: int
    tasks_embedded: int
    memories_embedded: int
    errors: int


@router.get("", response_model=list[EmbeddingRead])
async def read_embeddings(
    service: EmbeddingServiceDep,
    source_type: str | None = Query(default=None),
    q: str | None = Query(default=None, description="Search in content"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
):
    return await service.list(source_type=source_type, q=q, skip=skip, limit=limit)


@router.post("", response_model=EmbeddingRead, status_code=status.HTTP_201_CREATED)
async def create_embedding(data: EmbeddingCreate, service: EmbeddingServiceDep):
    return await service.embed(data)


@router.post("/search", response_model=list[EmbeddingSearchResult])
async def search_embeddings(request: EmbeddingSearchRequest, service: EmbeddingServiceDep):
    return await service.search(request)


@router.post("/backfill", response_model=BackfillResponse)
async def backfill_embeddings(service: EmbeddingServiceDep, session: DbSessionDep):
    """Embed all existing notes, tasks and unexpired memories. Safe to re-run (upserts)."""
    notes_embedded = 0
    note_titles_embedded = 0
    tasks_embedded = 0
    memories_embedded = 0
    errors = 0

    note_repo = NoteRepository(session)
    notes = [
        *await note_repo.get_notes(NoteFilters(limit=10_000, archived=False)),
        *await note_repo.get_notes(NoteFilters(limit=10_000, archived=True)),
    ]
    for note in notes:
        try:
            content = _note_embed_content(note.title, note.content)
            await service.embed(EmbeddingCreate(source_type="note", source_id=note.id, content=content))
            notes_embedded += 1
            if _has_distinct_title(note.title, note.content):
                await service.embed(EmbeddingCreate(source_type="note_title", source_id=note.id, content=note.title))
                note_titles_embedded += 1
        except Exception as exc:
            logger.warning("Backfill note embed failed: id=%d error=%s", note.id, exc)
            errors += 1

    tasks = await TaskRepository(session).get_tasks(TaskFilters(status="ALL", limit=10_000))
    for task in tasks:
        try:
            await service.embed(EmbeddingCreate(source_type="task", source_id=task.id, content=task.title))
            tasks_embedded += 1
        except Exception as exc:
            logger.warning("Backfill task embed failed: id=%d error=%s", task.id, exc)
            errors += 1

    memories = await MemoryRepository(session).list(MemoryFilters(limit=10_000))
    for memory in memories:
        try:
            await service.embed(EmbeddingCreate(source_type="memory", source_id=memory.id, content=memory.content))
            memories_embedded += 1
        except Exception as exc:
            logger.warning("Backfill memory embed failed: id=%d error=%s", memory.id, type(exc).__name__)
            errors += 1

    logger.info(
        "Backfill complete: notes=%d note_titles=%d tasks=%d memories=%d errors=%d",
        notes_embedded, note_titles_embedded, tasks_embedded, memories_embedded, errors,
    )
    return BackfillResponse(
        notes_embedded=notes_embedded,
        note_titles_embedded=note_titles_embedded,
        tasks_embedded=tasks_embedded,
        memories_embedded=memories_embedded,
        errors=errors,
    )


@router.get("/source-types", response_model=list[str])
async def read_embedding_source_types(service: EmbeddingServiceDep):
    return await service.list_source_types()


@router.delete("/{embedding_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_embedding(embedding_id: int, service: EmbeddingServiceDep):
    deleted = await service.delete(embedding_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Embedding not found")
