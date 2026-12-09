"""Fenced blocks inside an item's markdown `material`: ```theory (a generator spec) and ```alphatex (notation)."""
import re

_FENCE = re.compile(r"^```[ \t]*(\w+)[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)


def fenced_blocks(markdown: str | None, language: str) -> list[str]:
    """Every block fenced as ```<language>, in order."""
    if not markdown:
        return []
    return [body for lang, body in _FENCE.findall(markdown) if lang.lower() == language]


def first_block(markdown: str | None, language: str) -> str | None:
    blocks = fenced_blocks(markdown, language)
    return blocks[0] if blocks else None
