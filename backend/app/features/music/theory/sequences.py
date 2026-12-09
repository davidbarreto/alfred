"""Melodic sequences and directions over a list of notes in ascending order."""
from app.features.music.theory.notes import Note, TheorySpecError

SEQUENCES = ("straight", "3rds", "4ths", "groups-3", "groups-4")
DIRECTIONS = ("up", "down", "up-down")


def _sequenced(notes: list[Note], sequence: str) -> list[Note]:
    if sequence == "straight":
        return list(notes)
    if sequence in ("3rds", "4ths"):
        gap = 2 if sequence == "3rds" else 3
        return [note for i in range(len(notes) - gap) for note in (notes[i], notes[i + gap])]
    size = 3 if sequence == "groups-3" else 4
    return [note for i in range(len(notes) - size + 1) for note in notes[i:i + size]]


def apply(notes: list[Note], sequence: str, direction: str) -> list[Note]:
    """`up` sequences the ascending notes, `down` the descending ones, `up-down` both (the top note once)."""
    if sequence not in SEQUENCES:
        raise TheorySpecError(f"Unknown sequence {sequence!r}; known: {', '.join(SEQUENCES)}")
    if direction not in DIRECTIONS:
        raise TheorySpecError(f"Unknown direction {direction!r}; known: {', '.join(DIRECTIONS)}")
    up = _sequenced(notes, sequence)
    down = _sequenced(list(reversed(notes)), sequence)
    if direction == "up":
        return up
    if direction == "down":
        return down
    return up + (down[1:] if down and up and down[0] == up[-1] else down)
