"""Pitch classes, note names and the guitar fretboard (standard tuning). Pure functions."""
from dataclasses import dataclass

_NATURALS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_SHARP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

# MIDI pitch of each open string, string 1 (high E) to string 6 (low E).
STANDARD_TUNING = {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40}
MAX_FRET = 24


class TheorySpecError(ValueError):
    """A theory spec that cannot be turned into notes; the message says why (it becomes a 422)."""


@dataclass(frozen=True)
class Note:
    """One fretted note: string 1 is the high E. `chord` names the chord it starts, when it starts one."""

    string: int
    fret: int
    chord: str | None = None

    @property
    def pitch(self) -> int:
        return STANDARD_TUNING[self.string] + self.fret


def pitch_class(name: str) -> int:
    """C=0 ... B=11, from a name such as A, F#, Bb, Eb."""
    cleaned = name.strip()
    if not cleaned or cleaned[0].upper() not in _NATURALS:
        raise TheorySpecError(f"Unknown note {name!r}: use A-G with an optional # or b")
    value = _NATURALS[cleaned[0].upper()]
    for accidental in cleaned[1:]:
        if accidental == "#":
            value += 1
        elif accidental == "b":
            value -= 1
        else:
            raise TheorySpecError(f"Unknown note {name!r}: use A-G with an optional # or b")
    return value % 12


def note_name(pc: int) -> str:
    return _SHARP_NAMES[pc % 12]


def fret_of(pitch: int, string: int) -> int | None:
    """The fret that plays `pitch` on `string`, or None when it is off the neck."""
    fret = pitch - STANDARD_TUNING[string]
    return fret if 0 <= fret <= MAX_FRET else None


def parse_strings(value: str) -> list[int]:
    """'6-1' or '3-1' (low to high) into string numbers ordered from the lowest-pitched string."""
    try:
        low, high = (int(part) for part in value.split("-"))
    except ValueError as exc:
        raise TheorySpecError(f"strings must look like 6-1 or 3-1, not {value!r}") from exc
    if not (1 <= high < low <= 6):
        raise TheorySpecError(f"strings must run from a lower string to a higher one, e.g. 6-1 or 3-1, not {value!r}")
    return list(range(low, high - 1, -1))
