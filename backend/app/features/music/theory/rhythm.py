"""Subdivisions: how many notes per beat and how alphaTex writes them (4/4 bars)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Subdivision:
    per_beat: int
    duration: int  # alphaTex duration value (8 = eighth, 16 = sixteenth)
    tuplet: int | None = None


SUBDIVISIONS: dict[str, Subdivision] = {
    "quarters": Subdivision(1, 4),
    "8ths": Subdivision(2, 8),
    "triplets": Subdivision(3, 8, tuplet=3),
    "16ths": Subdivision(4, 16),
    "sextuplets": Subdivision(6, 16, tuplet=6),
}
BEATS_PER_BAR = 4
