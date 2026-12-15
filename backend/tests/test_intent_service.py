import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from app.assistant.intents.intent_service import (
    IntentResult,
    detect_intent,
    get_operation_type,
    get_top_intent_candidates,
)


def _make_embedding(source_id: int = 2):
    obj = MagicMock()
    obj.source_type = "intent_example"
    obj.source_id = source_id
    obj.model = "all-MiniLM-L6-v2"
    obj.dimensions = 384
    obj.embedded_at = datetime(2026, 6, 14, 12, 0, 0, tzinfo=timezone.utc)
    return obj


@pytest.fixture()
def mock_provider():
    with patch("app.assistant.intents.intent_service._provider") as p:
        p.embed = AsyncMock(return_value=[0.1] * 384)
        yield p


@pytest.fixture(autouse=True)
def no_names():
    with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock(return_value=[])):
        yield


@pytest.fixture()
def mock_repo():
    with patch("app.assistant.intents.intent_service.EmbeddingRepository") as cls:
        instance = cls.return_value
        yield instance


class TestDetectIntent:
    @pytest.mark.asyncio
    async def test_returns_matching_intent_and_confidence(self, mock_provider, mock_repo):
        # id=2 → "Add a task to buy groceries" → task.add
        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=2), 0.92)])

        result = await detect_intent("add groceries task", AsyncMock())

        assert result.intent == "task.add"
        assert result.confidence == 0.92
        assert result.source == "intent_detection"

    @pytest.mark.asyncio
    async def test_confidence_is_rounded_to_4_decimal_places(self, mock_provider, mock_repo):
        # id=12 → "Show me my to-do list" → task.list
        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=12), 0.876543210)])

        result = await detect_intent("what are my tasks", AsyncMock())

        assert result.confidence == 0.8765

    @pytest.mark.asyncio
    async def test_returns_unknown_when_no_results(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(return_value=[])

        result = await detect_intent("something", AsyncMock())

        assert result.intent == "unknown"
        assert result.confidence == 0.0
        assert result.source == "intent_detection"

    @pytest.mark.asyncio
    async def test_returns_unknown_for_unrecognised_source_id(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=9999), 0.75)])

        result = await detect_intent("something obscure", AsyncMock())

        assert result.intent == "unknown"
        assert result.confidence == 0.75

    @pytest.mark.asyncio
    async def test_source_type_filter_passed_to_repo(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(return_value=[])

        await detect_intent("any text", AsyncMock())

        mock_repo.search.assert_called_once()
        call_kwargs = mock_repo.search.call_args.kwargs
        assert call_kwargs["source_types"] == ["intent_example"]
        assert call_kwargs["limit"] == 1
        assert call_kwargs["threshold"] == 0.0

    @pytest.mark.asyncio
    async def test_result_is_intent_result_instance(self, mock_provider, mock_repo):
        # id=142 → "Tell me a joke" → unknown
        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=142), 0.55)])

        result = await detect_intent("joke please", AsyncMock())

        assert isinstance(result, IntentResult)
        assert result.intent == "unknown"


class TestGetTopIntentCandidates:
    @pytest.mark.asyncio
    async def test_ranks_by_similarity_descending(self, mock_provider, mock_repo):
        # id=216 -> recall.search, id=50 -> note.list, id=1 -> task.add
        mock_repo.search = AsyncMock(return_value=[
            (_make_embedding(source_id=50), 0.40),
            (_make_embedding(source_id=216), 0.55),
            (_make_embedding(source_id=1), 0.35),
        ])

        results = await get_top_intent_candidates("some text", AsyncMock(), limit=5)

        assert [r.intent for r in results] == ["recall.search", "note.list", "task.add"]
        assert results[0].confidence == 0.55

    @pytest.mark.asyncio
    async def test_dedupes_same_intent_keeping_best_score(self, mock_provider, mock_repo):
        # id=1 and id=2 are both task.add
        mock_repo.search = AsyncMock(return_value=[
            (_make_embedding(source_id=1), 0.30),
            (_make_embedding(source_id=2), 0.50),
        ])

        results = await get_top_intent_candidates("some text", AsyncMock(), limit=5)

        assert len(results) == 1
        assert results[0].intent == "task.add"
        assert results[0].confidence == 0.50

    @pytest.mark.asyncio
    async def test_excludes_unknown(self, mock_provider, mock_repo):
        # id=142 -> unknown
        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=142), 0.60)])

        results = await get_top_intent_candidates("some text", AsyncMock(), limit=5)

        assert results == []

    @pytest.mark.asyncio
    async def test_respects_limit(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(return_value=[
            (_make_embedding(source_id=1), 0.50),   # task.add
            (_make_embedding(source_id=216), 0.45),  # recall.search
            (_make_embedding(source_id=50), 0.40),   # note.list
        ])

        results = await get_top_intent_candidates("some text", AsyncMock(), limit=2)

        assert len(results) == 2

    @pytest.mark.asyncio
    async def test_no_results_returns_empty_list(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(return_value=[])

        results = await get_top_intent_candidates("some text", AsyncMock(), limit=5)

        assert results == []


class TestGetOperationType:
    def test_single_read_intent_returns_read(self):
        assert get_operation_type(["task.list"]) == "read"
        assert get_operation_type(["event.list"]) == "read"
        assert get_operation_type(["finance.spending_report"]) == "read"
        assert get_operation_type(["language.practice"]) == "read"

    def test_single_write_intent_returns_write(self):
        assert get_operation_type(["task.add"]) == "write"
        assert get_operation_type(["event.delete"]) == "write"

    def test_all_unknown_returns_none(self):
        assert get_operation_type(["unknown"]) is None
        assert get_operation_type(["unknown", "unknown"]) is None

    def test_write_wins_over_read_in_mixed_list(self):
        assert get_operation_type(["task.list", "task.add"]) == "write"

    def test_all_read_intents_return_read(self):
        assert get_operation_type(["task.list", "note.list"]) == "read"

    def test_unknown_ignored_when_other_intents_present(self):
        assert get_operation_type(["unknown", "task.list"]) == "read"
        assert get_operation_type(["unknown", "task.add"]) == "write"


class TestMetricOperationType:
    def test_open_timers_is_a_read(self):
        from app.assistant.intents.intent_service import get_operation_type

        assert get_operation_type(["metric.open"]) == "read"

    def test_start_stop_and_log_are_writes(self):
        from app.assistant.intents.intent_service import get_operation_type

        for intent in ("metric.start", "metric.stop", "metric.log"):
            assert get_operation_type([intent]) == "write"


class TestScoreAllExamples:
    @pytest.mark.asyncio
    async def test_searches_all_examples_without_a_threshold(self, mock_provider, mock_repo):
        from app.assistant.intents.intent_examples import INTENT_EXAMPLES
        from app.assistant.intents.intent_service import score_all_examples

        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=2), 0.9), (_make_embedding(source_id=3), -0.1)])

        scored = await score_all_examples("anything", AsyncMock())

        assert scored == [(2, 0.9), (3, -0.1)]
        kwargs = mock_repo.search.call_args.kwargs
        assert kwargs["limit"] == len(INTENT_EXAMPLES)
        assert kwargs["threshold"] == -1.0
        assert kwargs["source_types"] == ["intent_example"]


class TestDetectIntentMasking:
    @pytest.mark.asyncio
    async def test_below_threshold_retries_with_masked_text_and_keeps_the_better_score(self, mock_provider, mock_repo):
        # id=2 task.add scores low on the original, id=374 contact.birthday high on the masked text
        mock_repo.search = AsyncMock(side_effect=[
            [(_make_embedding(source_id=2), 0.5)],
            [(_make_embedding(source_id=409), 0.91)],
        ])
        with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock(return_value=["masked"])):
            result = await detect_intent("original", AsyncMock(), threshold=0.7)

        assert result.intent == "contact.birthday"
        assert result.confidence == 0.91
        assert [c.args[0] for c in mock_provider.embed.await_args_list] == ["original", "masked"]

    @pytest.mark.asyncio
    async def test_at_threshold_does_not_mask(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=2), 0.8)])
        with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock()) as mask:
            result = await detect_intent("original", AsyncMock(), threshold=0.7)

        assert result.confidence == 0.8
        mask.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_no_threshold_does_not_mask(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=2), 0.1)])
        with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock()) as mask:
            await detect_intent("original", AsyncMock())

        mask.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_unchanged_text_is_not_embedded_twice(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(return_value=[(_make_embedding(source_id=2), 0.5)])
        with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock(return_value=[])):
            result = await detect_intent("original", AsyncMock(), threshold=0.7)

        assert result.confidence == 0.5
        assert mock_provider.embed.await_count == 1

    @pytest.mark.asyncio
    async def test_second_variant_is_tried_when_the_first_still_misses(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(side_effect=[
            [(_make_embedding(source_id=2), 0.5)],
            [(_make_embedding(source_id=2), 0.6)],
            [(_make_embedding(source_id=409), 0.9)],
        ])
        with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock(return_value=["as person", "as place"])):
            result = await detect_intent("original", AsyncMock(), threshold=0.7)

        assert result.confidence == 0.9
        assert mock_provider.embed.await_count == 3

    @pytest.mark.asyncio
    async def test_second_variant_is_skipped_when_the_first_matches(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(side_effect=[
            [(_make_embedding(source_id=2), 0.5)],
            [(_make_embedding(source_id=409), 0.8)],
        ])
        with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock(return_value=["as person", "as place"])):
            result = await detect_intent("original", AsyncMock(), threshold=0.7)

        assert result.confidence == 0.8
        assert mock_provider.embed.await_count == 2

    @pytest.mark.asyncio
    async def test_worse_masked_score_is_ignored(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(side_effect=[
            [(_make_embedding(source_id=2), 0.5)],
            [(_make_embedding(source_id=409), 0.3)],
        ])
        with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock(return_value=["masked"])):
            result = await detect_intent("original", AsyncMock(), threshold=0.7)

        assert result.intent == "task.add"
        assert result.confidence == 0.5

    @pytest.mark.asyncio
    async def test_candidates_keep_the_best_score_of_text_and_masked_text(self, mock_provider, mock_repo):
        mock_repo.search = AsyncMock(side_effect=[
            [(_make_embedding(source_id=2), 0.5)],
            [(_make_embedding(source_id=409), 0.6), (_make_embedding(source_id=2), 0.4)],
        ])
        with patch("app.assistant.intents.intent_service.mask_names", new=AsyncMock(return_value=["masked"])):
            result = await get_top_intent_candidates("original", AsyncMock(), limit=3)

        assert [(r.intent, r.confidence) for r in result] == [("contact.birthday", 0.6), ("task.add", 0.5)]
