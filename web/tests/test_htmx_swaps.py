"""Guard: HTML fetched by hand and swapped in with innerHTML must go through htmx.process.

htmx only binds hx-* attributes on content it swaps itself. A partial inserted with
``el.innerHTML = await res.text()`` keeps dead hx-post/hx-get buttons until a reload
(the task checkbox bug: ticking a task after adding one sent no request at all).
"""

import re
from pathlib import Path

import pytest

_APP = Path(__file__).resolve().parents[1] / "app"
_SOURCES = sorted([*(_APP / "templates").rglob("*.html"), *(_APP / "static" / "js").rglob("*.js")])
_SWAP = re.compile(r"\.innerHTML\s*=\s*(await\s+\w+\.text\(\)|html)\s*;")
_LOOKAHEAD_LINES = 3


def _unprocessed_swaps(path: Path) -> list[str]:
    lines = path.read_text().splitlines()
    missing = []
    for i, line in enumerate(lines):
        if not _SWAP.search(line):
            continue
        window = "\n".join(lines[i : i + 1 + _LOOKAHEAD_LINES])
        if "htmx.process" not in window:
            missing.append(f"{path.relative_to(_APP)}:{i + 1}: {line.strip()}")
    return missing


def test_sources_found():
    assert any(p.name == "tasks.html" for p in _SOURCES)


@pytest.mark.parametrize("path", _SOURCES, ids=lambda p: str(p.relative_to(_APP)))
def test_fetched_html_swaps_are_processed_by_htmx(path: Path):
    assert _unprocessed_swaps(path) == []
