from typing import Literal

from pydantic import BaseModel, Field, model_validator

MAX_BATCH_TEXTS = 50
DEFAULT_MATCH_LIMIT = 10


class IntentTestRequest(BaseModel):
    text: str | None = None
    texts: list[str] | None = Field(default=None, max_length=MAX_BATCH_TEXTS)
    limit: int = Field(default=DEFAULT_MATCH_LIMIT, ge=1)
    expect: str | None = None

    @model_validator(mode="after")
    def _exactly_one_source(self) -> "IntentTestRequest":
        if (self.text is None) == (self.texts is None):
            raise ValueError("Give either text or texts")
        phrases = [self.text] if self.text is not None else (self.texts or [])
        if not phrases or any(not p.strip() for p in phrases):
            raise ValueError("Phrases must not be blank")
        return self

    def phrases(self) -> list[str]:
        return [self.text] if self.text is not None else list(self.texts or [])


class IntentMatch(BaseModel):
    rank: int
    similarity: float
    example_id: int
    phrase: str
    intent: str


class IntentBest(BaseModel):
    intent: str
    best_similarity: float
    best_phrase: str
    best_rank: int
    examples: int


class IntentExpected(BaseModel):
    intent: str
    best_similarity: float
    best_rank: int
    gap_to_winner: float


class IntentTestResult(BaseModel):
    text: str
    outcome: Literal["command", "shortlist", "no_command"]
    threshold: float
    shortlist_floor: float
    total_examples: int
    original_top: float
    masked_text: str | None = None  # the text with contact names replaced; None when none was found
    masked_top: float | None = None
    matches: list[IntentMatch]
    by_intent: list[IntentBest]
    expected: IntentExpected | None = None


class IntentTestResponse(BaseModel):
    results: list[IntentTestResult]
