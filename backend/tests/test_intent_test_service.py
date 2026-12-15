from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from app.assistant.intents.intent_examples import INTENT_EXAMPLES
from app.assistant.intents.intent_test_schemas import IntentTestRequest
from app.assistant.intents.intent_test_service import (
    IntentTestService,
    UnknownIntentError,
    known_intents,
)

pytestmark = pytest.mark.usefixtures("chat_tuning")

_BIRTHDAY = next(ex for ex in INTENT_EXAMPLES if ex.intent == "contact.birthday")
_TASK = next(ex for ex in INTENT_EXAMPLES if ex.intent == "task.add")


def _scores(top: float = 0.5, birthday: float = 0.3):
    """All examples scored low except one task.add (top) and one contact.birthday."""
    scored = [(ex.id, 0.1) for ex in INTENT_EXAMPLES]
    scored = [(i, s) for i, s in scored if i not in (_BIRTHDAY.id, _TASK.id)]
    scored += [(_BIRTHDAY.id, birthday), (_TASK.id, top)]
    return scored  # deliberately unsorted: the service ranks


@pytest.fixture()
def service():
    with patch("app.assistant.intents.intent_test_service.score_all_examples", new_callable=AsyncMock) as score:
        score.return_value = _scores()
        svc = IntentTestService(AsyncMock())
        svc._score = score
        with patch("app.assistant.intents.intent_test_service.mask_names", new=AsyncMock(side_effect=lambda t, s: t)):
            yield svc


class TestRanking:
    @pytest.mark.asyncio
    async def test_ranks_best_first_and_trims_to_limit(self, service):
        resp = await service.test(IntentTestRequest(text="x", limit=2))
        matches = resp.results[0].matches
        assert [m.rank for m in matches] == [1, 2]
        assert matches[0].intent == "task.add" and matches[0].similarity == 0.5
        assert matches[1].intent == "contact.birthday"

    @pytest.mark.asyncio
    async def test_total_examples_counts_every_example_not_just_limit(self, service):
        resp = await service.test(IntentTestRequest(text="x", limit=1))
        assert resp.results[0].total_examples == len(INTENT_EXAMPLES)

    @pytest.mark.asyncio
    async def test_limit_above_example_count_returns_all(self, service):
        resp = await service.test(IntentTestRequest(text="x", limit=10_000))
        assert len(resp.results[0].matches) == len(INTENT_EXAMPLES)

    @pytest.mark.asyncio
    async def test_by_intent_has_best_rank_and_example_count(self, service):
        resp = await service.test(IntentTestRequest(text="x"))
        by = {b.intent: b for b in resp.results[0].by_intent}
        assert by["task.add"].best_rank == 1
        assert by["contact.birthday"].best_rank == 2
        assert by["contact.birthday"].best_phrase == _BIRTHDAY.text
        assert by["contact.birthday"].examples == sum(1 for e in INTENT_EXAMPLES if e.intent == "contact.birthday")
        assert [b.best_rank for b in resp.results[0].by_intent] == sorted(b.best_rank for b in resp.results[0].by_intent)

    @pytest.mark.asyncio
    async def test_scores_unknown_example_ids_are_ignored(self, service):
        service._score.return_value = _scores() + [(999_999, 0.99)]
        resp = await service.test(IntentTestRequest(text="x"))
        assert resp.results[0].matches[0].similarity == 0.5


class TestOutcome:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("top", "outcome"), [(0.9, "command"), (0.5, "shortlist"), (0.2, "no_command")]
    )
    async def test_outcome_from_thresholds(self, service, top, outcome):
        service._score.return_value = _scores(top=top, birthday=0.05)
        result = (await service.test(IntentTestRequest(text="x"))).results[0]
        assert result.outcome == outcome
        assert result.threshold == 0.7 and result.shortlist_floor == 0.4

    @pytest.mark.asyncio
    async def test_below_threshold_rows_are_not_hidden(self, service):
        service._score.return_value = _scores(top=0.2, birthday=0.15)
        resp = await service.test(IntentTestRequest(text="x", limit=3))
        assert len(resp.results[0].matches) == 3


class TestExpect:
    @pytest.mark.asyncio
    async def test_expected_reports_rank_and_gap(self, service):
        resp = await service.test(IntentTestRequest(text="x", expect="contact.birthday"))
        expected = resp.results[0].expected
        assert expected.best_rank == 2
        assert expected.best_similarity == 0.3
        assert expected.gap_to_winner == 0.2

    @pytest.mark.asyncio
    async def test_expected_winner_has_zero_gap(self, service):
        resp = await service.test(IntentTestRequest(text="x", expect="task.add"))
        assert resp.results[0].expected.gap_to_winner == 0

    @pytest.mark.asyncio
    async def test_no_expect_means_no_expected(self, service):
        assert (await service.test(IntentTestRequest(text="x"))).results[0].expected is None

    @pytest.mark.asyncio
    async def test_unknown_expect_lists_valid_intents(self, service):
        with pytest.raises(UnknownIntentError) as exc:
            await service.test(IntentTestRequest(text="x", expect="nope.nope"))
        assert "task.add" in str(exc.value)
        assert known_intents()[0] in str(exc.value)


class TestBatch:
    @pytest.mark.asyncio
    async def test_one_result_per_phrase(self, service):
        resp = await service.test(IntentTestRequest(texts=["a", "b", "c"]))
        assert [r.text for r in resp.results] == ["a", "b", "c"]
        assert service._score.await_count == 3

    def test_batch_cap(self):
        with pytest.raises(ValidationError):
            IntentTestRequest(texts=["a"] * 51)

    def test_batch_at_cap_is_allowed(self):
        assert len(IntentTestRequest(texts=["a"] * 50).phrases()) == 50

    def test_needs_exactly_one_of_text_and_texts(self):
        with pytest.raises(ValidationError):
            IntentTestRequest()
        with pytest.raises(ValidationError):
            IntentTestRequest(text="a", texts=["b"])

    @pytest.mark.parametrize("kwargs", [{"text": "  "}, {"texts": ["ok", ""]}, {"texts": []}])
    def test_blank_phrases_rejected(self, kwargs):
        with pytest.raises(ValidationError):
            IntentTestRequest(**kwargs)

    def test_limit_must_be_positive(self):
        with pytest.raises(ValidationError):
            IntentTestRequest(text="a", limit=0)


class TestMasking:
    @pytest.mark.asyncio
    async def test_reports_both_scores_and_uses_masked_ranking_below_threshold(self, service):
        service._score.side_effect = [_scores(top=0.5), _scores(top=0.9)]
        with patch("app.assistant.intents.intent_test_service.mask_names", new=AsyncMock(return_value="masked text")):
            resp = await service.test(IntentTestRequest(text="x"))

        r = resp.results[0]
        assert (r.original_top, r.masked_top, r.masked_text) == (0.5, 0.9, "masked text")
        assert r.matches[0].similarity == 0.9
        assert r.outcome == "command"

    @pytest.mark.asyncio
    async def test_original_wins_when_it_already_matches(self, service):
        service._score.side_effect = [_scores(top=0.8), _scores(top=0.95)]
        with patch("app.assistant.intents.intent_test_service.mask_names", new=AsyncMock(return_value="masked text")):
            resp = await service.test(IntentTestRequest(text="x"))

        r = resp.results[0]
        assert r.matches[0].similarity == 0.8
        assert r.masked_top == 0.95

    @pytest.mark.asyncio
    async def test_no_masked_fields_when_nothing_was_masked(self, service):
        resp = await service.test(IntentTestRequest(text="x"))

        r = resp.results[0]
        assert r.masked_text is None and r.masked_top is None
        assert r.original_top == 0.5
