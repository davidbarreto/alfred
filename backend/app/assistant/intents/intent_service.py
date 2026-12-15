from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.intents.intent_examples import INTENT_EXAMPLES
from app.features.core.embeddings.repository import EmbeddingRepository
from app.integrations.sentence_transformers.provider import (
    SentenceTransformerEmbeddingProvider,
)

logger = logging.getLogger(__name__)

_READ_INTENTS: frozenset[str] = frozenset({
    "task.list",
    "task.search",
    "task.pending",
    "note.list",
    "note.search",
    "event.list",
    "finance.transaction_list",
    "finance.spending_report",
    "finance.spending_average",
    "finance.spending_top",
    "finance.spending_tags",
    "finance.budget_status",
    "finance.balance_forecast",
    "shopping.list",
    "wishlist.list",
    "language.practice",
    "language.review",
    "cs.context",
    "recall.search",
    "assistant.focus",
    "weather.current",
    "metric.open",
    "travel_trip.list",
    "travel_trip.get",
    "place.list",
    "contact.birthday",
    "contact.birthdays",
    "contact.search",
    "contact.list",
})


def get_operation_type(intents: list[str]) -> Literal["read", "write"] | None:
    known = [i for i in intents if i != "unknown"]
    if not known:
        return None
    return "write" if any(i not in _READ_INTENTS for i in known) else "read"


class IntentResult(BaseModel):
    intent: str
    confidence: float
    source: Literal["intent_detection"] = "intent_detection"


# Lazy-loads the model on first call via @cached_property on the provider.
_provider = SentenceTransformerEmbeddingProvider()

# Map example.id → intent label for reverse-lookup after similarity search.
_INTENT_BY_ID: dict[int, str] = {ex.id: ex.intent for ex in INTENT_EXAMPLES}


async def detect_intent(text: str, session: AsyncSession) -> IntentResult:
    vector = await _provider.embed(text)
    repo = EmbeddingRepository(session)
    results = await repo.search(
        query_vector=vector,
        source_types=["intent_example"],
        limit=1,
        threshold=0.0,
    )
    if not results:
        logger.debug("Intent detection: no embedding matches for text=%r", text[:100])
        return IntentResult(intent="unknown", confidence=0.0)
    embedding, similarity = results[0]
    intent = _INTENT_BY_ID.get(embedding.source_id, "unknown")
    logger.debug("Intent detected: intent=%s confidence=%.4f source_id=%d", intent, similarity, embedding.source_id)
    return IntentResult(intent=intent, confidence=round(similarity, 4))


async def score_all_examples(text: str, session: AsyncSession) -> list[tuple[int, float]]:
    """Every intent example as (example id, cosine similarity), best first, with no threshold.

    Uses the same provider and search as detect_intent, so a ranking built from it is what
    detection sees. Negative similarities are included.
    """
    vector = await _provider.embed(text)
    repo = EmbeddingRepository(session)
    results = await repo.search(
        query_vector=vector,
        source_types=["intent_example"],
        limit=len(INTENT_EXAMPLES),
        threshold=-1.0,
    )
    return [(embedding.source_id, similarity) for embedding, similarity in results]


async def get_top_intent_candidates(text: str, session: AsyncSession, limit: int) -> list[IntentResult]:
    """Top-N distinct intents by embedding similarity (best-scoring example per intent),
    for the shortlist+LLM fallback when no single intent clears the confidence threshold."""
    vector = await _provider.embed(text)
    repo = EmbeddingRepository(session)
    results = await repo.search(
        query_vector=vector, source_types=["intent_example"], limit=limit * 3, threshold=0.0
    )
    best_by_intent: dict[str, float] = {}
    for embedding, similarity in results:
        intent = _INTENT_BY_ID.get(embedding.source_id, "unknown")
        if intent == "unknown":
            continue
        if intent not in best_by_intent or similarity > best_by_intent[intent]:
            best_by_intent[intent] = similarity
    ranked = sorted(best_by_intent.items(), key=lambda pair: -pair[1])[:limit]
    return [IntentResult(intent=i, confidence=round(s, 4)) for i, s in ranked]
