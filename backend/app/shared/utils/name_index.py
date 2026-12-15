"""The names Alfred knows (contacts, places, cities) as one lookup table, cached for a few minutes.

Intent detection masks them (assistant/intents/name_masking.py); services call invalidate_name_index()
after they create, edit or delete one. The table is loaded by a function the caller passes, so this
module imports no feature.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Awaitable, Callable

from app.features.organizer.contacts.name_match import fold

_CACHE_SECONDS = 300
MIN_WORD_LENGTH = 3

# Most specific first: a name that is both a contact and a place counts as the contact.
KINDS = ("person", "place", "city")


@dataclass(frozen=True)
class NameIndex:
    runs: dict[tuple[str, ...], frozenset[str]]  # multi-word names and first+last pairs, folded -> kinds
    words: dict[str, frozenset[str]]  # single folded words of MIN_WORD_LENGTH or more letters -> kinds

    @property
    def empty(self) -> bool:
        return not self.runs and not self.words

    def person_words(self) -> list[str]:
        return [word for word, kinds in self.words.items() if "person" in kinds]


def _add(table: dict, key, kind: str) -> None:
    table[key] = table.get(key, frozenset()) | {kind}


def build_name_index(names_by_kind: dict[str, list[str]], min_word_length: dict[str, int] | None = None) -> NameIndex:
    """`min_word_length` raises the bar for single-word names of a kind (places named like a plain word)."""
    runs: dict[tuple[str, ...], frozenset[str]] = {}
    words: dict[str, frozenset[str]] = {}
    for kind, names in names_by_kind.items():
        shortest = max(MIN_WORD_LENGTH, (min_word_length or {}).get(kind, 0))
        for name in names:
            parts = fold(name)
            if len(parts) == 1:
                if len(parts[0]) >= shortest:
                    _add(words, parts[0], kind)
            elif parts:
                _add(runs, tuple(parts), kind)
                if kind == "person":  # a contact is also found by first name, last name, or first + last
                    _add(runs, (parts[0], parts[-1]), kind)
                    for part in parts:
                        if len(part) >= shortest:
                            _add(words, part, kind)
    return NameIndex(runs=runs, words=words)


_cache: tuple[float, NameIndex] | None = None


def invalidate_name_index() -> None:
    """Forget the cached names: call when a contact, place or city is created, edited, deleted or synced."""
    global _cache
    _cache = None


async def get_name_index(load: Callable[[], Awaitable[NameIndex]]) -> NameIndex:
    global _cache
    if _cache is not None and time.monotonic() - _cache[0] < _CACHE_SECONDS:
        return _cache[1]
    index = await load()
    _cache = (time.monotonic(), index)
    return index
