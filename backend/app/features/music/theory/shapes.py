"""Where notes go on the neck: 3-notes-per-string patterns, fret windows (boxes, CAGED), string-set arpeggios and
chromatic patterns. Pure functions; every list comes back in ascending pitch."""
from app.features.music.theory.notes import STANDARD_TUNING, Note, TheorySpecError, fret_of, note_name, pitch_class

ALL_STRINGS = [6, 5, 4, 3, 2, 1]
BOX_SPAN = 4  # frets in a position box: one per finger

# CAGED: the string carrying the open chord's root and its fret in open position. Moved up the neck, the open
# position's nut becomes the barre at (root fret in the key - open root fret).
_CAGED_ROOTS = {"C": (5, 3), "A": (5, 0), "G": (6, 3), "E": (6, 0), "D": (4, 0)}


def three_nps(pcs: list[int], start_fret: int, strings: list[int] | None = None) -> list[Note]:
    """Three notes per string, ascending, from the first scale note at or above `start_fret` on the lowest string."""
    strings = strings or ALL_STRINGS
    if len(pcs) != 7:
        raise TheorySpecError("system 3nps needs a seven-note scale; use system position or caged for pentatonics and blues")
    lowest = strings[0]
    first = next(
        (STANDARD_TUNING[lowest] + fret for fret in range(start_fret, start_fret + 12)
         if (STANDARD_TUNING[lowest] + fret) % 12 in pcs),
        None,
    )
    pitches = _scale_pitches_from(first, pcs, 3 * len(strings))
    notes = []
    for index, pitch in enumerate(pitches):
        string = strings[index // 3]
        fret = fret_of(pitch, string)
        if fret is None:
            raise TheorySpecError(f"The pattern runs off the neck on string {string}: choose a lower position")
        notes.append(Note(string, fret))
    return notes


def _scale_pitches_from(first: int, pcs: list[int], count: int) -> list[int]:
    pitches, pitch = [], first
    while len(pitches) < count:
        if pitch % 12 in pcs:
            pitches.append(pitch)
        pitch += 1
    return pitches


def window(pcs: list[int], low: int, high: int, strings: list[int] | None = None) -> list[Note]:
    """Every note of `pcs` between frets `low` and `high` on the strings, ascending. A pitch reachable on two strings
    is played on the lower one."""
    if low < 0 or high > 24 or low > high:
        raise TheorySpecError("The position is off the neck: use a fret from 0 to 20")
    seen: set[int] = set()
    notes = []
    for string in strings or ALL_STRINGS:
        for fret in range(low, high + 1):
            pitch = STANDARD_TUNING[string] + fret
            if pitch % 12 in pcs and pitch not in seen:
                seen.add(pitch)
                notes.append(Note(string, fret))
    return sorted(notes, key=lambda n: n.pitch)


def position_box(pcs: list[int], position: int, strings: list[int] | None = None) -> list[Note]:
    """A one-finger-per-fret box: frets `position` to `position` + 3."""
    return window(pcs, position, position + BOX_SPAN - 1, strings)


def caged_box(pcs: list[int], key: str, shape: str, strings: list[int] | None = None) -> list[Note]:
    """The CAGED shape of the key's root chord moved up the neck: frets from one below its barre to three above."""
    letter = shape.strip().upper()
    if letter not in _CAGED_ROOTS:
        raise TheorySpecError(f"Unknown CAGED shape {shape!r}: use C, A, G, E or D")
    root_string, open_root_fret = _CAGED_ROOTS[letter]
    root_fret = (pitch_class(key) - STANDARD_TUNING[root_string]) % 12
    barre = (root_fret - open_root_fret) % 12
    return window(pcs, max(0, barre - 1), barre + 3, strings)


def string_set_arpeggio(pcs: list[int], strings: list[int], position: int) -> list[Note]:
    """One chord tone per string (a sweep shape): the lowest chord tone at or above `position` on the lowest string,
    then each next chord tone up on the next string."""
    lowest = strings[0]
    start = next(
        (fret for fret in range(position, position + 12) if (STANDARD_TUNING[lowest] + fret) % 12 in pcs), None
    )
    notes = [Note(lowest, start)]
    pitch = notes[0].pitch
    for string in strings[1:]:
        pitch = next(p for p in range(pitch + 1, pitch + 13) if p % 12 in pcs)
        fret = fret_of(pitch, string)
        if fret is None:
            raise TheorySpecError(f"Chord tone {note_name(pitch % 12)} is not on string {string} here: choose another position")
        notes.append(Note(string, fret))
    return notes


def chromatic(pattern: str, position: int, strings: list[int]) -> list[Note]:
    """A finger pattern (1234, 1324, ...) played on each string, low to high: finger n plays fret position + n - 1."""
    if not pattern.isdigit() or sorted(pattern) != sorted(set(pattern)) or not set(pattern) <= set("1234"):
        raise TheorySpecError(f"pattern must use fingers 1-4 once each, e.g. 1234 or 1324, not {pattern!r}")
    if position < 1 or position + 3 > 24:
        raise TheorySpecError("position must be a fret from 1 to 21")
    return [Note(string, position + int(finger) - 1) for string in strings for finger in pattern]
