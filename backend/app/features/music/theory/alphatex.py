"""Notes to alphaTex (rendered by alphaTab on the portal) and to a plain-text tab for chat previews."""
import math

from app.features.music.theory.notes import Note
from app.features.music.theory.rhythm import BEATS_PER_BAR, Subdivision

_STRING_NAMES = {1: "e", 2: "B", 3: "G", 4: "D", 5: "A", 6: "E"}


def bar_count(note_count: int, subdivision: Subdivision) -> int:
    return max(1, math.ceil(note_count / (subdivision.per_beat * BEATS_PER_BAR)))


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _beat(token: str, subdivision: Subdivision, chord: str | None) -> str:
    effects = []
    if subdivision.tuplet:
        effects.append(f"tu {subdivision.tuplet}")
    if chord:
        effects.append(f"ch {_quoted(chord)}")
    return token + ("{" + " ".join(effects) + "}" if effects else "")


def to_alphatex(notes: list[Note], subdivision: Subdivision, tempo: int, title: str) -> str:
    """4/4 bars of `notes` at one subdivision (alphaTex strings: 1 = high E); the last bar is filled with rests."""
    per_bar = subdivision.per_beat * BEATS_PER_BAR
    bars = []
    for start in range(0, bar_count(len(notes), subdivision) * per_bar, per_bar):
        beats = [
            _beat(f"{n.fret}.{n.string}", subdivision, n.chord) if (n := (notes[i] if i < len(notes) else None))
            else _beat("r", subdivision, None)
            for i in range(start, start + per_bar)
        ]
        bars.append(f":{subdivision.duration} " + " ".join(beats))
    header = f"\\title {_quoted(title)}\n\\tempo {tempo}\n.\n\\staff {{tabs}}\n"
    return header + " |\n".join(bars) + "\n"


def to_text_tab(notes: list[Note], per_line: int = 16) -> str:
    """A plain six-line tab of the notes (for checking frets in a chat), `per_line` notes per block."""
    blocks = []
    for start in range(0, len(notes), per_line):
        chunk = notes[start:start + per_line]
        width = [max(2, len(str(n.fret)) + 1) for n in chunk]
        lines = []
        for string in range(1, 7):
            cells = [
                (str(n.fret) if n.string == string else "").ljust(w, "-") for n, w in zip(chunk, width, strict=True)
            ]
            lines.append(f"{_STRING_NAMES[string]}|-" + "".join(cells) + "|")
        chords = " ".join(dict.fromkeys(n.chord for n in chunk if n.chord))
        blocks.append((chords + "\n" if chords else "") + "\n".join(lines))
    return "\n\n".join(blocks)
