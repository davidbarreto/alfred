"""The contact names as a lookup table, cached for a few minutes, for masking names in intent detection."""
from __future__ import annotations

import time
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.organizer.contacts.name_match import fold
from app.features.organizer.contacts.repository import ContactRepository

_CACHE_SECONDS = 300
MIN_WORD_LENGTH = 3


@dataclass(frozen=True)
class NameIndex:
    runs: frozenset[tuple[str, ...]]  # multi-word names and first+last pairs, folded
    words: frozenset[str]  # single folded words of MIN_WORD_LENGTH or more letters

    @property
    def empty(self) -> bool:
        return not self.runs and not self.words


_cache: tuple[float, NameIndex] | None = None


def invalidate_name_index() -> None:
    """Forget the cached names: call when a contact is created, edited, deleted or synced."""
    global _cache
    _cache = None


def build_name_index(names: list[str]) -> NameIndex:
    runs: set[tuple[str, ...]] = set()
    words: set[str] = set()
    for name in names:
        parts = fold(name)
        if len(parts) > 1:
            runs.add(tuple(parts))
            runs.add((parts[0], parts[-1]))
        words.update(part for part in parts if len(part) >= MIN_WORD_LENGTH)
    return NameIndex(runs=frozenset(runs), words=frozenset(words))


async def get_name_index(session: AsyncSession) -> NameIndex:
    global _cache
    if _cache is not None and time.monotonic() - _cache[0] < _CACHE_SECONDS:
        return _cache[1]
    index = build_name_index(await ContactRepository(session).get_all_names())
    _cache = (time.monotonic(), index)
    return index
