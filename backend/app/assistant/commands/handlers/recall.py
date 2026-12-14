import logging
from typing import Any

from fastapi import HTTPException, status

from app.features.core.chat_settings.schemas import DEFAULT_RECALL_LIMIT, DEFAULT_RECALL_THRESHOLD
from app.features.core.chat_settings.service import ChatSettingsService
from app.features.core.embeddings.service import EmbeddingService
from app.features.core.embeddings.user_context import search_user_context
from app.features.organizer.notes.service import NoteService

logger = logging.getLogger(__name__)


async def handle_recall(
    command: str,
    arguments: dict[str, Any],
    embedding_service: EmbeddingService,
    note_service: NoteService | None = None,
    chat_settings: ChatSettingsService | None = None,
) -> Any:
    logger.debug("handle_recall: command=%s args_keys=%s", command, list(arguments.keys()))

    if command != "search":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown recall command: {command}")

    query = str(arguments.get("query", "")).strip()
    if not query:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Recall requires a query")
    if chat_settings is not None:
        tuning = await chat_settings.get()
        limit, threshold = tuning.recall_limit, tuning.recall_threshold
    else:
        limit, threshold = DEFAULT_RECALL_LIMIT, DEFAULT_RECALL_THRESHOLD

    hits = await search_user_context(
        embedding_service, query, limit=limit, threshold=threshold, feature="recall", note_service=note_service
    )
    logger.debug("handle_recall: query=%r results=%d", query, len(hits))
    return [
        {"type": hit.source_type, "source_id": hit.source_id, "content": hit.content, "similarity": hit.similarity}
        for hit in hits
    ]
