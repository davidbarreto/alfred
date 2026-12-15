"""Replace the names the user's data knows with a fixed placeholder per kind, so a name does not sink a match.

Intent detection is a 1-NN embedding match, and a person's name moves the embedding a lot. Examples
write a name as a ``{person}``, ``{place}`` or ``{city}`` marker that embedding expands to that kind's placeholder;
a phrase gets every contact, place and city name it contains replaced by the same placeholders. The masked text is used
only for the embedding: extraction, handlers and chat keep the original text.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import get_args

from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.intents.intent_examples import PLACEHOLDER_BY_KIND
from app.features.location.cities.repository import CityRepository
from app.features.location.places.constants import PlaceKind
from app.features.location.places.repository import PlaceRepository
from app.features.organizer.contacts.name_match import fold
from app.features.organizer.contacts.repository import ContactRepository
from app.shared.utils.name_index import KINDS, NameIndex, build_name_index, get_name_index

logger = logging.getLogger(__name__)

_MAX_RUN = 3
_MIN_FUZZY_LENGTH = 4
_MIN_PLACE_WORD_LENGTH = 5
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
        SequenceMatcher(None, word, name).ratio() >= _FUZZY_RATIO for name in index.person_words()
    )


def _kinds_of(kinds: frozenset[str]) -> list[str]:
    return [kind for kind in KINDS if kind in kinds]


def _single_kinds(text: str, token: _Token, index: NameIndex) -> list[str]:
    if len(token.folded) != 1:
        return []
    word = token.folded[0]
    if word in index.words:
        return _kinds_of(index.words[word])
    name_shaped = token.possessive or _lead_word(text, token) in _NAME_LEAD_WORDS
    return ["person"] if name_shaped and _is_close(word, index) else []


def _spans(text: str, index: NameIndex) -> list[tuple[int, int, list[str]]]:
    """Each name found as (start, end, the kinds it can be, most specific first)."""
    tokens = _tokens(text)
    spans: list[tuple[int, int, list[str]]] = []
    i = 0
    while i < len(tokens):
        size, kinds = 0, []
        for run in range(min(_MAX_RUN, len(tokens) - i), 1, -1):
            key = tuple(word for token in tokens[i : i + run] for word in token.folded)
            if key in index.runs:
                size, kinds = run, _kinds_of(index.runs[key])
                break
        if size == 0:
            kinds = _single_kinds(text, tokens[i], index)
            size = 1 if kinds else 0
        if size:
            spans.append((tokens[i].start, tokens[i + size - 1].base_end, kinds))
            i += size
        else:
            i += 1
    return spans


def _apply(text: str, spans: list[tuple[int, int, list[str]]], choice: int) -> str:
    masked = text
    for start, end, kinds in reversed(spans):
        kind = kinds[choice] if choice < len(kinds) else kinds[0]
        masked = masked[:start] + PLACEHOLDER_BY_KIND[kind] + masked[end:]
    return masked


def mask_variants(text: str, index: NameIndex) -> list[str]:
    """The text with every known name replaced by its kind's placeholder; empty when it has none.

    A name that is two kinds (a contact and a shop both called "Carolina") counts as the most specific
    kind (person) in the first variant; a second variant, only then, reads each such name as its next kind.
    """
    spans = _spans(text, index)
    if not spans:
        return []
    variants = [_apply(text, spans, 0)]
    if any(len(kinds) > 1 for _, _, kinds in spans):
        variants.append(_apply(text, spans, 1))
    return [v for v in dict.fromkeys(variants) if v != text]


# Single-word places named like a kind ("Gym", "Market") would mask ordinary words; home and work are never masked.
_SKIPPED_KINDS = frozenset({"home", "work"})
_GENERIC_WORDS = frozenset({"office", "bank", "store", "center", "centre", "station", "airport", "church", "hospital"})


async def _load_index(session: AsyncSession) -> NameIndex:
    generic = {word for text in (*get_args(PlaceKind), *_GENERIC_WORDS) for word in fold(text)}
    places = [
        name
        for name, kind in await PlaceRepository(session).active_names_and_kinds()
        if kind not in _SKIPPED_KINDS and not (len(fold(name)) == 1 and fold(name)[0] in generic)
    ]
    return build_name_index(
        {
            "person": await ContactRepository(session).get_all_names(),
            "place": places,
            "city": await CityRepository(session).names(),
        },
        min_word_length={"place": _MIN_PLACE_WORD_LENGTH, "city": _MIN_FUZZY_LENGTH},
    )


async def mask_names(text: str, session: AsyncSession) -> list[str]:
    """Versions of the text with the names Alfred knows replaced by placeholders; empty when it has none."""
    index = await get_name_index(lambda: _load_index(session))
    if index.empty:
        return []
    variants = mask_variants(text, index)
    if variants:
        logger.debug("Names masked in a phrase for intent matching: variants=%d", len(variants))
    return variants
