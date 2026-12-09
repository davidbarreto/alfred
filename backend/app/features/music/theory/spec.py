"""The theory spec an advisor writes in an item's ```theory block: `key: value` lines, never notes.

Example (synthetic):
    kind: scale
    key: A
    scale: dorian
    system: 3nps
    position: 5
    sequence: 3rds
    subdivision: 16ths
    tempo: 100
"""
from dataclasses import dataclass

from app.features.music.theory.notes import TheorySpecError
from app.features.music.theory.rhythm import SUBDIVISIONS
from app.features.music.theory.sequences import DIRECTIONS, SEQUENCES

KINDS = ("scale", "arpeggio", "arpeggio-progression", "chromatic")
SYSTEMS = ("3nps", "position", "caged")

_ALLOWED = {
    "scale": {"key", "scale", "system", "position", "shape", "strings"},
    "arpeggio": {"key", "chord", "strings", "position", "system", "shape"},
    "arpeggio-progression": {"chords", "beats_per_chord", "position"},
    "chromatic": {"pattern", "position", "strings"},
}
_COMMON = {"kind", "sequence", "direction", "subdivision", "tempo", "title", "tuning"}


@dataclass(frozen=True)
class TheorySpec:
    kind: str
    fields: dict[str, str]
    sequence: str = "straight"
    direction: str = "up"
    subdivision: str = "8ths"
    tempo: int = 80
    title: str | None = None

    def text(self, key: str, default: str | None = None) -> str | None:
        return self.fields.get(key, default)

    def required(self, key: str) -> str:
        value = self.fields.get(key)
        if value is None:
            raise TheorySpecError(f"kind {self.kind} needs {key}")
        return value

    def number(self, key: str, default: int | None = None) -> int:
        value = self.fields.get(key)
        if value is None:
            if default is None:
                raise TheorySpecError(f"kind {self.kind} needs {key}")
            return default
        try:
            return int(value)
        except ValueError as exc:
            raise TheorySpecError(f"{key} must be a whole number, not {value!r}") from exc


def parse_spec(text: str) -> TheorySpec:
    """Parse and check a spec (lines, or `;`-separated on one line); raises TheorySpecError with the reason."""
    fields: dict[str, str] = {}
    for number, raw in enumerate(text.replace(";", "\n").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if ":" not in line:
            raise TheorySpecError(f"Line {number} is not `key: value`: {raw.strip()!r}")
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower().replace("-", "_")
        if not value:
            raise TheorySpecError(f"{key} has no value")
        fields[key] = value
    kind = fields.pop("kind", None)
    if kind not in KINDS:
        raise TheorySpecError(f"kind must be one of {', '.join(KINDS)}" + (f", not {kind!r}" if kind else ""))
    unknown = set(fields) - _ALLOWED[kind] - _COMMON
    if unknown:
        raise TheorySpecError(f"Unknown key(s) for kind {kind}: {', '.join(sorted(unknown))}")
    if fields.get("tuning", "standard") != "standard":
        raise TheorySpecError("Only standard tuning is supported")
    if fields.get("system", "position") not in SYSTEMS:
        raise TheorySpecError(f"system must be one of {', '.join(SYSTEMS)}")
    sequence = fields.pop("sequence", "straight")
    direction = fields.pop("direction", "up")
    subdivision = fields.pop("subdivision", "8ths")
    if sequence not in SEQUENCES:
        raise TheorySpecError(f"sequence must be one of {', '.join(SEQUENCES)}")
    if direction not in DIRECTIONS:
        raise TheorySpecError(f"direction must be one of {', '.join(DIRECTIONS)}")
    if subdivision not in SUBDIVISIONS:
        raise TheorySpecError(f"subdivision must be one of {', '.join(SUBDIVISIONS)}")
    tempo_text = fields.pop("tempo", "80")
    if not tempo_text.isdigit() or not 20 <= int(tempo_text) <= 400:
        raise TheorySpecError("tempo must be a whole number of BPM between 20 and 400")
    title = fields.pop("title", None)
    return TheorySpec(
        kind=kind, fields=fields, sequence=sequence, direction=direction, subdivision=subdivision,
        tempo=int(tempo_text), title=title,
    )
