import json
import pytest
from datetime import datetime
from unittest.mock import ANY, AsyncMock, MagicMock, patch

from app.features.core.memories.extraction_service import MemoryExtractionService
from app.features.core.memories.schemas import MemoryRead, MemoryUpsertResult
from app.shared.protocols.llm import LlmResponse

pytestmark = pytest.mark.usefixtures("chat_tuning")


def _make_llm_provider(response_text: str) -> MagicMock:
    provider = MagicMock()
    provider.complete = AsyncMock(
        return_value=LlmResponse(text=response_text, tokens_input=10, tokens_output=5)
    )
    return provider


def _make_embedding_provider() -> MagicMock:
    provider = MagicMock()
    provider.model = "all-MiniLM-L6-v2"
    provider.dimensions = 384
    return provider


def _make_upsert_result(created: bool = True) -> MemoryUpsertResult:
    return MemoryUpsertResult(
        memory=MemoryRead(
            id=99,
            category="fact",
            content="existing memory",
            importance=0.5,
            confidence=1.0,
            active=True,
            created_at=datetime(2024, 1, 1),
            updated_at=datetime(2024, 1, 1),
        ),
        created=created,
    )


def _make_service(response_text: str, finish_reason: str | None = None) -> MemoryExtractionService:
    llm_provider = MagicMock()
    llm_provider.complete = AsyncMock(
        return_value=LlmResponse(text=response_text, tokens_input=10, tokens_output=5, finish_reason=finish_reason)
    )
    return MemoryExtractionService(llm_provider=llm_provider, embedding_provider=MagicMock())


async def _extract(response_text: str, message_id: int = 1, finish_reason: str | None = None):
    """Run one extraction with the session, services and LLM log mocked."""
    memory_service = AsyncMock()
    memory_service.upsert = AsyncMock(return_value=_make_upsert_result())
    session_ctx = MagicMock()
    session_ctx.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())
    session_ctx.return_value.__aexit__ = AsyncMock(return_value=False)
    module = "app.features.core.memories.extraction_service"
    with (
        patch(f"{module}.async_session", session_ctx),
        patch(f"{module}.MemoryService", return_value=memory_service),
        patch(f"{module}.EmbeddingService", return_value=AsyncMock()),
        patch(f"{module}.create_llm_call", AsyncMock()) as llm_log,
    ):
        await _make_service(response_text, finish_reason).extract_and_save("a message", message_id=message_id)
    return memory_service, llm_log


def _candidates(**overrides) -> str:
    candidate = {"category": "fact", "content": "Likes coffee", "importance": 0.6, "confidence": 0.9, **overrides}
    return json.dumps([candidate])


class TestMemoryExtractionService:
    async def test_saves_a_valid_candidate_through_upsert(self):
        memory_service, _ = await _extract(_candidates(category="preference", content="Prefers dark mode"), message_id=3)

        memory_service.upsert.assert_awaited_once()
        data = memory_service.upsert.await_args.args[0]
        assert (data.category, data.content, data.origin_message_id) == ("preference", "Prefers dark mode", 3)
        assert memory_service.upsert.await_args.kwargs == {"dedup_threshold": ANY, "importance_bump": ANY}
        memory_service.create.assert_not_called()

    async def test_logs_finish_reason_to_llm_calls(self):
        _, llm_log = await _extract(_candidates(), finish_reason="STOP")

        assert llm_log.await_args.kwargs["finish_reason"] == "STOP"

    async def test_skips_extraction_when_llm_returns_empty(self):
        memory_service, _ = await _extract("[]")

        memory_service.upsert.assert_not_called()

    async def test_handles_invalid_json_gracefully(self):
        memory_service, _ = await _extract("not valid json")

        memory_service.upsert.assert_not_called()

    async def test_strips_markdown_fences_from_llm_response(self):
        memory_service, _ = await _extract(f"```json\n{_candidates()}\n```")

        memory_service.upsert.assert_awaited_once()

    async def test_unknown_category_is_skipped(self):
        memory_service, _ = await _extract(_candidates(category="transient"))

        memory_service.upsert.assert_not_called()

    async def test_blank_content_is_skipped(self):
        memory_service, _ = await _extract(_candidates(content="   "))

        memory_service.upsert.assert_not_called()

    async def test_sets_expires_at_from_expires_days(self):
        memory_service, _ = await _extract(_candidates(expires_days=5))

        assert memory_service.upsert.await_args.args[0].expires_at is not None

    async def test_leaves_expires_at_empty_without_expires_days(self):
        memory_service, _ = await _extract(_candidates(expires_days=None))

        assert memory_service.upsert.await_args.args[0].expires_at is None

    async def test_keeps_the_topic(self):
        memory_service, _ = await _extract(_candidates(topic="Home"))

        assert memory_service.upsert.await_args.args[0].topic == "home"

    @pytest.mark.parametrize("topic", [None, "", "two words", "x" * 51, 7, ["home"]])
    async def test_invalid_or_missing_topic_is_left_empty(self, topic):
        memory_service, _ = await _extract(_candidates(topic=topic))

        assert memory_service.upsert.await_args.args[0].topic is None
