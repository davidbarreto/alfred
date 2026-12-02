import unicodedata


def normalize_tag_name(name: str) -> str:
    """Tags are stored trimmed and lowercase, so "Family" and "family" are the same tag everywhere."""
    return name.strip().lower()


def plain_tag_name(name: str) -> str:
    """A tag name without accents ("León" -> "leon"): how place names (cities, countries) become finance tags."""
    decomposed = unicodedata.normalize("NFD", normalize_tag_name(name))
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
