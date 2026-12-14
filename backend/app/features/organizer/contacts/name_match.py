"""Match a typed or transcribed name against contact names, across alphabets and spelling variants."""
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Callable, Sequence, TypeVar

T = TypeVar("T")

_CYRILLIC = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e", "ё": "e", "є": "e", "ж": "zh",
    "з": "z", "и": "i", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "sch", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "iu", "я": "ia",
})  # fmt: skip
# Applied to both sides after transliteration, in order.
_LATIN_VARIANTS = (("shch", "sch"), ("kh", "h"), ("x", "ks"), ("yo", "e"), ("ye", "e"), ("y", "i"))
_POSSESSIVE = re.compile(r"['’]s\b", re.IGNORECASE)
_CLOSE_RATIO = 0.8
_CLOSE_MIN_LENGTH = 4

_WHOLE_WORD, _PREFIX, _SUBSTRING, _CLOSE = range(4)


def fold(text: str) -> list[str]:
    """The comparable words of a name: lowercase Latin without accents or common spelling differences."""
    latin = unicodedata.normalize("NFC", text).lower().translate(_CYRILLIC)
    latin = "".join(c for c in unicodedata.normalize("NFKD", latin) if not unicodedata.combining(c))
    for variant, canonical in _LATIN_VARIANTS:
        latin = latin.replace(variant, canonical)
    latin = re.sub(r"(.)\1+", r"\1", latin)
    return re.findall(r"[^\W_]+", latin)


def _rank(query: list[str], name: list[str]) -> int | None:
    if all(word in name for word in query):
        return _WHOLE_WORD
    if all(any(part.startswith(word) for part in name) for word in query):
        return _PREFIX
    if " ".join(query) in " ".join(name):
        return _SUBSTRING
    if all(
        len(word) >= _CLOSE_MIN_LENGTH
        and any(SequenceMatcher(None, word, part).ratio() >= _CLOSE_RATIO for part in name)
        for word in query
    ):
        return _CLOSE
    return None


def _ranked(query: str, items: Sequence[T], key: Callable[[T], str]) -> list[tuple[int, T]]:
    words = fold(_POSSESSIVE.sub("", query))
    if not words:
        return []
    hits = [(rank, item) for item in items if (rank := _rank(words, fold(key(item)))) is not None]
    return sorted(hits, key=lambda hit: hit[0])


def best_matches(query: str, items: Sequence[T], *, key: Callable[[T], str]) -> list[T]:
    """Only the hits of the best rank found: for answering a question about one person."""
    hits = _ranked(query, items, key)
    return [item for rank, item in hits if rank == hits[0][0]]


def search_matches(query: str, items: Sequence[T], *, key: Callable[[T], str]) -> list[T]:
    """Every exact, prefix and substring hit, best first; close spellings only when there is none."""
    hits = _ranked(query, items, key)
    direct = [item for rank, item in hits if rank != _CLOSE]
    return direct or [item for _, item in hits]
