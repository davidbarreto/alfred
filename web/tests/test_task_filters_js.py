"""The filtering rules of the tasks page, which run in the browser (`static/js/task-filters.js`)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "app" / "static" / "js" / "task-filters.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _call(function: str, *args):
    program = (f"const f = require({json.dumps(str(_SCRIPT))});"
               f"process.stdout.write(JSON.stringify(f.{function}(...{json.dumps(args)})));")
    return json.loads(subprocess.run(["node", "-e", program], capture_output=True, text=True, check=True).stdout)


def _filters(text="", where="", repeats="", tags=()):
    return {"text": text, "where": where, "repeats": repeats, "tags": list(tags)}


_TASK = {"title": "Water the Plants", "where": "home", "repeats": "weekly", "tags": ["House", "green"]}


@pytest.mark.parametrize("filters,expected", [
    (_filters(), True),
    (_filters(text="  plants "), True),
    (_filters(text="hous"), True),
    (_filters(text="invoice"), False),
    (_filters(where="home"), True),
    (_filters(where="phone"), False),
    (_filters(repeats="weekly"), True),
    (_filters(repeats="daily"), False),
    (_filters(repeats="recurring"), True),
    (_filters(repeats="one-off"), False),
    (_filters(tags=["house"]), True),
    (_filters(tags=["work", "green"]), True),
    (_filters(tags=["work"]), False),
    (_filters(text="plants", where="phone"), False),
])
def test_matches(filters, expected):
    assert _call("matches", _TASK, filters) is expected


def test_any_recurring_leaves_one_offs_out():
    assert _call("matches", {**_TASK, "repeats": "one-off"}, _filters(repeats="recurring")) is False


_STORED = json.dumps({"where": "phone", "repeats": "daily", "tags": ["Work"]})


@pytest.mark.parametrize("search,stored,expected", [
    ("", None, _filters()),
    ("", "not json", _filters()),
    ("", _STORED, _filters(where="phone", repeats="daily", tags=["Work"])),
    ("?filter=habits", _STORED, _filters(where="phone", repeats="daily", tags=["Work"])),
    # A link says what to show: nothing remembered narrows it further.
    ("?repeats=recurring", _STORED, _filters(repeats="recurring")),
    ("?where=home", _STORED, _filters(where="home")),
    ("?tag=a&tag=b", _STORED, _filters(tags=["a", "b"])),
])
def test_initial_state(search, stored, expected):
    assert _call("initialState", search, stored) == expected


def test_search_text_is_never_restored():
    assert _call("initialState", "", json.dumps({"text": "old search"}))["text"] == ""


@pytest.mark.parametrize("filters,expected", [
    (_filters(), False), (_filters(text="  "), False), (_filters(text="a"), True), (_filters(tags=["a"]), True),
])
def test_is_active(filters, expected):
    assert _call("isActive", filters) is expected
