"""Replace the names the user's data knows with one fixed placeholder, so a name does not sink a match.

Intent detection is a 1-NN embedding match, and a person's name moves the embedding a lot. Examples
are written with a ``{person}`` marker that seeding expands to PERSON_PLACEHOLDER; a phrase gets every
contact name it contains replaced by the same placeholder before embedding. The masked text is used
only for the embedding: extraction, handlers and chat keep the original text.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.intents.intent_examples import PERSON_PLACEHOLDER
from app.features.organizer.contacts.name_match import fold
from app.features.organizer.contacts.name_index import NameIndex, get_name_index

logger = logging.getLogger(__name__)

_MAX_RUN = 3
_MIN_FUZZY_LENGTH = 4
_FUZZY_RATIO = 0.8
_TOKEN = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
_POSSESSIVE = re.compile(r"['’]s$", re.IGNORECASE)
# A word right before a name when someone asks about a person; a typo is only forgiven there.
_NAME_LEAD_WORDS = frozenset({
    "is", "was", "does", "call", "phone", "text", "message", "with", "for", "about", "of", "from",
    "to", "meet", "contact", "tell", "congratulate", "ask", "see", "find",
})


@dataclass(frozen=True)
class _Token:
    start: int
    base_end: int  # end of the word without a possessive 's
    folded: tuple[str, ...]
    possessive: bool


def _tokens(text: str) -> list[_Token]:
    tokens = []
    for match in _TOKEN.finditer(text):
        base = _POSSESSIVE.sub("", match.group())
        tokens.append(_Token(
            start=match.start(),
            base_end=match.start() + len(base),
            folded=tuple(fold(base)),
            possessive=len(base) != len(match.group()),
        ))
    return tokens


def _lead_word(text: str, token: _Token) -> str:
    words = re.findall(r"[^\W_]+", text[: token.start].lower())
    return words[-1] if words else ""


def _is_close(word: str, index: NameIndex) -> bool:
    return len(word) >= _MIN_FUZZY_LENGTH and any(
        SequenceMatcher(None, word, name).ratio() >= _FUZZY_RATIO for name in index.words
    )


def _single_match(text: str, token: _Token, index: NameIndex) -> bool:
    if len(token.folded) != 1:
        return False
    word = token.folded[0]
    if word in index.words:
        return True
    name_shaped = token.possessive or _lead_word(text, token) in _NAME_LEAD_WORDS
    return name_shaped and _is_close(word, index)


def _mask_with(text: str, index: NameIndex) -> str:
    tokens = _tokens(text)
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(tokens):
        size = 0
        for run in range(min(_MAX_RUN, len(tokens) - i), 1, -1):
            key = tuple(word for token in tokens[i : i + run] for word in token.folded)
            if key in index.runs:
                size = run
                break
        if size == 0 and _single_match(text, tokens[i], index):
            size = 1
        if size:
            spans.append((tokens[i].start, tokens[i + size - 1].base_end))
            i += size
        else:
            i += 1
    masked = text
    for start, end in reversed(spans):
        masked = masked[:start] + PERSON_PLACEHOLDER + masked[end:]
    return masked


async def mask_names(text: str, session: AsyncSession) -> str:
    """The text with every contact name replaced by PERSON_PLACEHOLDER; the text itself when none is found."""
    index = await get_name_index(session)
    if index.empty:
        return text
    masked = _mask_with(text, index)
    if masked != text:
        logger.debug("Names masked in a phrase for intent matching")
    return masked
