"""A theory spec to notes and alphaTex. Deterministic, no LLM: the advisor writes the spec, code writes the notes."""
from dataclasses import dataclass

from app.features.music.theory import sequences, shapes
from app.features.music.theory.alphatex import bar_count, to_alphatex, to_text_tab
from app.features.music.theory.notes import Note, TheorySpecError, parse_strings
from app.features.music.theory.rhythm import SUBDIVISIONS
from app.features.music.theory.scales import CHORDS, chord_pcs, parse_chord_symbol, scale_pcs
from app.features.music.theory.spec import TheorySpec, parse_spec

MAX_NOTES = 2000


@dataclass(frozen=True)
class RenderedTheory:
    notes: list[Note]
    alphatex: str
    bars: int
    text_tab: str


def render(text: str) -> RenderedTheory:
    """Parse a spec and render it; raises TheorySpecError with the reason."""
    spec = parse_spec(text)
    subdivision = SUBDIVISIONS[spec.subdivision]
    notes = notes_for(spec)
    if not notes:
        raise TheorySpecError("The spec gives no notes")
    if len(notes) > MAX_NOTES:
        raise TheorySpecError(f"The spec gives {len(notes)} notes; keep it under {MAX_NOTES}")
    return RenderedTheory(
        notes=notes,
        alphatex=to_alphatex(notes, subdivision, spec.tempo, spec.title or _title(spec)),
        bars=bar_count(len(notes), subdivision),
        text_tab=to_text_tab(notes),
    )


def notes_for(spec: TheorySpec) -> list[Note]:
    if spec.kind == "arpeggio-progression":
        return _progression(spec, SUBDIVISIONS[spec.subdivision].per_beat)
    strings = parse_strings(spec.text("strings", "6-1"))
    if spec.kind == "scale":
        pcs = scale_pcs(spec.required("key"), spec.required("scale"))
        base = _placed(spec, pcs, strings, default_system="position")
    elif spec.kind == "arpeggio":
        quality = spec.required("chord")
        if quality not in CHORDS:
            raise TheorySpecError(f"chord must be one of {', '.join(CHORDS)} (the key gives the root)")
        pcs = chord_pcs(spec.required("key"), quality)
        if "system" not in spec.fields and "strings" in spec.fields:
            base = shapes.string_set_arpeggio(pcs, strings, spec.number("position", 0))
        else:
            base = _placed(spec, pcs, strings, default_system="position")
    else:
        base = shapes.chromatic(spec.text("pattern", "1234"), spec.number("position", 1), strings)
    return sequences.apply(base, spec.sequence, spec.direction)


def _placed(spec: TheorySpec, pcs: list[int], strings: list[int], default_system: str) -> list[Note]:
    system = spec.text("system", default_system)
    if system == "3nps":
        return shapes.three_nps(pcs, spec.number("position"), strings)
    if system == "caged":
        return shapes.caged_box(pcs, spec.required("key"), spec.required("shape"), strings)
    return shapes.position_box(pcs, spec.number("position"), strings)


def _progression(spec: TheorySpec, per_beat: int) -> list[Note]:
    """Chord tones of each chord in the position box, changing exactly on the chord change: each chord starts on its
    tone nearest the last note played, then the line keeps moving, turning at the box's edges."""
    symbols = spec.required("chords").replace(",", " ").split()
    beats = spec.number("beats_per_chord", 4)
    if not 1 <= beats <= 16:
        raise TheorySpecError("beats_per_chord must be between 1 and 16")
    position = spec.number("position", 5)
    notes: list[Note] = []
    step = 1
    for symbol in symbols:
        tones = shapes.window(parse_chord_symbol(symbol), max(0, position - 1), position + 3)
        if not tones:
            raise TheorySpecError(f"No tones of {symbol} around fret {position}")
        if notes:
            last = notes[-1].pitch
            index = min(range(len(tones)), key=lambda i: (abs(tones[i].pitch - last), -step * tones[i].pitch))
        else:
            index = 0
        for count in range(beats * per_beat):
            tone = tones[index]
            notes.append(Note(tone.string, tone.fret, chord=symbol if count == 0 else None))
            if len(tones) > 1:
                if not 0 <= index + step < len(tones):
                    step = -step
                index += step
    return notes


def _title(spec: TheorySpec) -> str:
    if spec.kind == "arpeggio-progression":
        return spec.required("chords")
    if spec.kind == "chromatic":
        return f"Chromatic {spec.text('pattern', '1234')}"
    name = spec.fields.get("scale") or spec.fields.get("chord")
    parts = [f"{spec.fields.get('key', '')} {name}".strip(), spec.fields.get("system", "")]
    if spec.sequence != "straight":
        parts.append(spec.sequence)
    return ", ".join(p for p in parts if p)
