"""Scale and chord formulas as semitones above the root."""
from app.features.music.theory.notes import TheorySpecError, pitch_class

SCALES: dict[str, tuple[int, ...]] = {
    "major": (0, 2, 4, 5, 7, 9, 11),
    "ionian": (0, 2, 4, 5, 7, 9, 11),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "aeolian": (0, 2, 3, 5, 7, 8, 10),
    "natural-minor": (0, 2, 3, 5, 7, 8, 10),
    "minor": (0, 2, 3, 5, 7, 8, 10),
    "locrian": (0, 1, 3, 5, 6, 8, 10),
    "harmonic-minor": (0, 2, 3, 5, 7, 8, 11),
    "melodic-minor": (0, 2, 3, 5, 7, 9, 11),
    "pentatonic-major": (0, 2, 4, 7, 9),
    "pentatonic-minor": (0, 3, 5, 7, 10),
    "blues": (0, 3, 5, 6, 7, 10),
}

CHORDS: dict[str, tuple[int, ...]] = {
    "maj": (0, 4, 7),
    "min": (0, 3, 7),
    "dim": (0, 3, 6),
    "aug": (0, 4, 8),
    "maj7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "7": (0, 4, 7, 10),
    "m7b5": (0, 3, 6, 10),
    "dim7": (0, 3, 6, 9),
}

# Chord symbol suffixes (as written in a progression) to a quality above.
_SUFFIXES = {
    "": "maj", "maj": "maj", "M": "maj", "m": "min", "min": "min", "-": "min", "dim": "dim", "°": "dim",
    "aug": "aug", "+": "aug", "maj7": "maj7", "M7": "maj7", "Δ": "maj7", "Δ7": "maj7", "m7": "m7", "min7": "m7",
    "-7": "m7", "7": "7", "dom7": "7", "m7b5": "m7b5", "ø": "m7b5", "ø7": "m7b5", "dim7": "dim7", "°7": "dim7",
}


def scale_pcs(key: str, scale: str) -> list[int]:
    if scale not in SCALES:
        raise TheorySpecError(f"Unknown scale {scale!r}; known: {', '.join(SCALES)}")
    root = pitch_class(key)
    return [(root + step) % 12 for step in SCALES[scale]]


def chord_pcs(root: str, quality: str) -> list[int]:
    if quality not in CHORDS:
        raise TheorySpecError(f"Unknown chord quality {quality!r}; known: {', '.join(CHORDS)}")
    base = pitch_class(root)
    return [(base + step) % 12 for step in CHORDS[quality]]


def parse_chord_symbol(symbol: str) -> list[int]:
    """Chord tones of a symbol such as Am7, D7, Gmaj7, F#m7b5, Bbdim7 (root first)."""
    root_len = 2 if len(symbol) > 1 and symbol[1] in "#b" else 1
    root, suffix = symbol[:root_len], symbol[root_len:]
    if suffix not in _SUFFIXES:
        raise TheorySpecError(f"Unknown chord {symbol!r}: use triads or sevenths such as Am7, D7, Gmaj7, F#m7b5")
    return chord_pcs(root, _SUFFIXES[suffix])
