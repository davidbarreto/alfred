# Theory specs

An exercise's notation is a spec in a ```` ```theory ```` block of the item's material (`item_add --material`, `item_update --material`, or an item in a path's JSON). Alfred's theory generator turns it into notes and tab (alphaTex), shown and played on the portal. You write the spec, never the notes. Before writing, preview it: `alfred_study theory` with the spec returns a plain six-line tab, the bar count and the alphaTex. Check the frets against what you meant; an item whose block doesn't render is refused (the error says why).

Format: `key: value` lines (in the `theory` command, `;` also separates keys). Standard tuning only. Strings are numbered 1 (high E) to 6 (low E); `strings: 6-1` means all of them, low to high.

## Kinds

| kind | Keys | Notes come from |
|---|---|---|
| `scale` | `key`, `scale`, `system`, `position` or `shape` | `system: 3nps`: three notes per string from the first scale note at or above fret `position` on the lowest string (seven-note scales only). `system: position` (default): every scale note in a 4-fret box from `position`. `system: caged` + `shape: C/A/G/E/D`: the key's root chord shape moved up the neck, one fret below its barre to three above |
| `arpeggio` | `key`, `chord`, and `strings` + `position`, or `system` | `strings: 3-1` (no `system`): one chord tone per string from `position`, the sweep shapes. With `system: position` or `caged`, every chord tone in the box |
| `arpeggio-progression` | `chords`, `beats_per_chord`, `position` | each chord's tones in the box around `position`, changing exactly on the chord change; each chord starts on its tone nearest the last note played, and the line turns at the box's edges. Chord names show over the tab |
| `chromatic` | `pattern`, `position`, `strings` | finger n plays fret `position + n - 1`, string by string (spider and permutation exercises) |

Scales: `major` (`ionian`), `dorian`, `phrygian`, `lydian`, `mixolydian`, `aeolian` (`natural-minor`, `minor`), `locrian`, `harmonic-minor`, `melodic-minor`, `pentatonic-major`, `pentatonic-minor`, `blues`.
Chord qualities (`arpeggio`): `maj`, `min`, `dim`, `aug`, `maj7`, `m7`, `7`, `m7b5`, `dim7`. In `chords` (progressions) write symbols: `Am7 D7 Gmaj7 Cmaj7`, `F#m7b5`, `Bbdim7`.

Common keys:
- `sequence`: `straight` (default), `3rds`, `4ths`, `groups-3`, `groups-4`.
- `direction`: `up` (default), `down`, `up-down` (the top note once).
- `subdivision`: `quarters`, `8ths` (default), `triplets`, `16ths`, `sextuplets`. Bars are 4/4; the last one is filled with rests.
- `tempo`: BPM written in the score (default 80); the session page plays it at any speed %.
- `title`: shown above the score (default: built from the spec).

A BPM objective names the subdivision too ("16ths at 120"): put the same subdivision in the spec.

## Examples (synthetic)

```theory
kind: scale
key: A
scale: dorian
system: 3nps
position: 5
sequence: 3rds
subdivision: 16ths
tempo: 100
```

```theory
kind: arpeggio
key: A
chord: min
strings: 3-1
position: 5
direction: up-down
subdivision: triplets
tempo: 90
```

```theory
kind: arpeggio-progression
chords: Am7 D7 Gmaj7 Cmaj7
beats_per_chord: 2
position: 5
subdivision: 8ths
tempo: 90
```

```theory
kind: chromatic
pattern: 1324
position: 5
direction: up-down
subdivision: 16ths
tempo: 100
```

Not supported yet (write the item without notation and a link, or ask for the teacher's sheet): drop-2/drop-3 and shell voicings, ii-V-I in 12 keys, other tunings.
