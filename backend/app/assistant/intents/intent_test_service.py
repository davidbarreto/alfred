import logging
from collections import Counter

from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.intents.intent_examples import INTENT_EXAMPLES
from app.assistant.intents.intent_service import score_all_examples
from app.assistant.intents.intent_test_schemas import (
    IntentBest,
    IntentExpected,
    IntentMatch,
    IntentTestRequest,
    IntentTestResponse,
    IntentTestResult,
)
from app.assistant.intents.name_masking import mask_names
from app.features.core.chat_settings.service import ChatSettingsService

logger = logging.getLogger(__name__)

_EXAMPLE_BY_ID = {ex.id: ex for ex in INTENT_EXAMPLES}
_EXAMPLES_PER_INTENT: dict[str, int] = dict(Counter(ex.intent for ex in INTENT_EXAMPLES))


class UnknownIntentError(ValueError):
    """`expect` named an intent that has no examples."""


def known_intents() -> list[str]:
    return sorted(_EXAMPLES_PER_INTENT)


class IntentTestService:
    """Read-only: scores text against every intent example, as detection does, and ranks them."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._settings = ChatSettingsService(session)

    async def test(self, request: IntentTestRequest) -> IntentTestResponse:
        if request.expect is not None and request.expect not in _EXAMPLES_PER_INTENT:
            raise UnknownIntentError(
                f"Unknown intent {request.expect!r}. Valid intents: {', '.join(known_intents())}"
            )
        tuning = await self._settings.get()
        results = [
            await self._test_one(text, request, tuning.intent_threshold, tuning.intent_shortlist_floor)
            for text in request.phrases()
        ]
        logger.debug("Intent test: phrases=%d", len(results))
        return IntentTestResponse(results=results)

    async def _scored(self, text: str) -> list[tuple[int, float]]:
        scored = [
            (example_id, similarity)
            for example_id, similarity in await score_all_examples(text, self._session)
            if example_id in _EXAMPLE_BY_ID
        ]
        scored.sort(key=lambda pair: -pair[1])
        return scored

    async def _test_one(
        self, text: str, request: IntentTestRequest, threshold: float, floor: float
    ) -> IntentTestResult:
        scored = await self._scored(text)
        original_top = scored[0][1] if scored else 0.0
        masked_text: str | None = None
        masked_top: float | None = None
        masked_scored: list[tuple[int, float]] = []
        for variant in await mask_names(text, self._session):
            variant_scored = await self._scored(variant)
            variant_top = variant_scored[0][1] if variant_scored else 0.0
            if masked_top is None or variant_top > masked_top:
                masked_text, masked_top, masked_scored = variant, variant_top, variant_scored
        # Detection only tries the masked text when the original misses the threshold.
        if masked_top is not None and original_top < threshold and masked_top > original_top:
            scored = masked_scored

        best: dict[str, IntentBest] = {}
        matches: list[IntentMatch] = []
        for rank, (example_id, similarity) in enumerate(scored, start=1):
            example = _EXAMPLE_BY_ID[example_id]
            similarity = round(similarity, 4)
            if rank <= request.limit:
                matches.append(IntentMatch(
                    rank=rank, similarity=similarity, example_id=example_id,
                    phrase=example.text, intent=example.intent,
                ))
            if example.intent not in best:
                best[example.intent] = IntentBest(
                    intent=example.intent, best_similarity=similarity, best_phrase=example.text,
                    best_rank=rank, examples=_EXAMPLES_PER_INTENT[example.intent],
                )

        by_intent = sorted(best.values(), key=lambda b: b.best_rank)
        top = scored[0][1] if scored else 0.0
        if top >= threshold:
            outcome = "command"
        elif top >= floor:
            outcome = "shortlist"
        else:
            outcome = "no_command"

        expected = None
        if request.expect is not None and request.expect in best:
            hit = best[request.expect]
            expected = IntentExpected(
                intent=hit.intent, best_similarity=hit.best_similarity, best_rank=hit.best_rank,
                gap_to_winner=round(round(top, 4) - hit.best_similarity, 4),
            )
        return IntentTestResult(
            text=text, outcome=outcome, threshold=threshold, shortlist_floor=floor,
            total_examples=len(scored), original_top=round(original_top, 4), masked_text=masked_text,
            masked_top=None if masked_top is None else round(masked_top, 4), matches=matches, by_intent=by_intent, expected=expected,
        )
