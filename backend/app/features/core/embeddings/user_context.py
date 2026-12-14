"""What Alfred searches when it looks for something about the user: one scope for chat replies and recall."""
import logging
from dataclasses import dataclass

from app.features.core.embeddings.schemas import EmbeddingSearchRequest
from app.features.core.embeddings.service import EmbeddingService
from app.features.organizer.notes.service import NoteService
from app.features.travel.notes_index import NOTE_SOURCE_TYPES

logger = logging.getLogger(__name__)

# "note_title" is a second, title-only embedding kept alongside the full
# "note" embedding (see app.features.organizer.notes.service) so short,
# title-shaped queries still score well against notes with a long body.
# It's collapsed back onto "note" below so a single note never appears twice.
# The travel notes columns (a trip, leg, stay, visit or place note) are indexed with their own source types;
# their content starts with a label ("Stay at Hotel Example: ...") so a hit says what it belongs to.
USER_CONTEXT_SOURCE_TYPES = ["memory", "note", "note_title", "task", *NOTE_SOURCE_TYPES]
_TITLE_TO_CANONICAL_TYPE = {"note_title": "note"}


@dataclass
class ContextHit:
    source_type: str
    source_id: int
    content: str
    similarity: float
    title_only: bool = False


async def search_user_context(
    embedding_service: EmbeddingService,
    query: str,
    *,
    limit: int,
    threshold: float,
    feature: str,
    note_service: NoteService | None = None,
) -> list[ContextHit]:
    """The best `limit` hits, one per item. Without a note service a title-only note hit keeps just its title."""
    results = await embedding_service.search(
        EmbeddingSearchRequest(
            query=query,
            source_types=USER_CONTEXT_SOURCE_TYPES,
            # Fetch extra headroom since a matching note can surface as two rows
            # (full note + title) that collapse into one result.
            limit=limit * 2,
            threshold=threshold,
            feature=feature,
        )
    )
    hits = _dedupe(results)[:limit]
    if note_service is not None:
        await _fill_note_content(hits, note_service)
    return hits


def _dedupe(results: list) -> list[ContextHit]:
    """Collapse the "note" and "note_title" hits for the same note into one entry.

    Keeps the best similarity score seen for the note (whichever embedding
    matched harder) but prefers the full-note content for display, since a
    title-only hit's content is just the title.
    """
    merged: dict[tuple[str, int], ContextHit] = {}
    for r in sorted(results, key=lambda r: r.similarity, reverse=True):
        source_type = _TITLE_TO_CANONICAL_TYPE.get(r.source_type, r.source_type)
        title_only = r.source_type == "note_title"
        existing = merged.get((source_type, r.source_id))
        if existing is None:
            merged[(source_type, r.source_id)] = ContextHit(
                source_type, r.source_id, r.content, r.similarity, title_only
            )
        elif not title_only:
            existing.content = r.content
            existing.title_only = False
    return list(merged.values())


async def _fill_note_content(hits: list[ContextHit], note_service: NoteService) -> None:
    """Fill in the full note when a result only ever matched the title embedding.

    A title-shaped query (e.g. "find my Go project note") can score above the
    threshold against the "note_title" embedding while the full "note"
    embedding (title + body) falls short, since the body dilutes the match.
    In that case `content` would otherwise be just the title.
    """
    for hit in hits:
        if not hit.title_only:
            continue
        note = await note_service.get_note(hit.source_id)
        if note is not None:
            hit.content = f"{note.title}: {note.content}" if note.content else note.title
            logger.debug("User context: filled note id=%d from its title hit", hit.source_id)
