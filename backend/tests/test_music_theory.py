import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.features.music.theory import sequences, shapes
from app.features.music.theory.alphatex import to_alphatex, to_text_tab
from app.features.music.theory.blocks import fenced_blocks, first_block
from app.features.music.theory.generator import render
from app.features.music.theory.notes import Note, TheorySpecError, parse_strings, pitch_class
from app.features.music.theory.rhythm import SUBDIVISIONS
from app.features.music.theory.scales import parse_chord_symbol, scale_pcs
from app.features.music.theory.spec import parse_spec
from app.features.study.plans.schemas import StudyPlanItemCreate, StudyPlanItemUpdate

AUTH = {"Authorization": "Bearer test-api-token"}


def _frets(notes: list[Note]) -> list[tuple[int, int]]:
    return [(n.string, n.fret) for n in notes]


def _spec(**fields) -> str:
    return "\n".join(f"{key}: {value}" for key, value in fields.items())


class TestNotes:
    @pytest.mark.parametrize(("name", "pc"), [("C", 0), ("F#", 6), ("Gb", 6), ("Bb", 10), ("B#", 0), ("a", 9)])
    def test_pitch_class(self, name, pc):
        assert pitch_class(name) == pc

    @pytest.mark.parametrize("name", ["H", "", "C$"])
    def test_unknown_note(self, name):
        with pytest.raises(TheorySpecError):
            pitch_class(name)

    def test_strings(self):
        assert parse_strings("6-1") == [6, 5, 4, 3, 2, 1]
        assert parse_strings("3-1") == [3, 2, 1]
        with pytest.raises(TheorySpecError):
            parse_strings("1-3")

    def test_chord_symbols(self):
        assert parse_chord_symbol("Am7") == [9, 0, 4, 7]
        assert parse_chord_symbol("F#m7b5") == [6, 9, 0, 4]
        assert parse_chord_symbol("Bbmaj7") == [10, 2, 5, 9]
        with pytest.raises(TheorySpecError):
            parse_chord_symbol("Am13")


class TestShapes:
    def test_g_major_three_notes_per_string(self):
        notes = shapes.three_nps(scale_pcs("G", "major"), 3)
        assert _frets(notes) == [
            (6, 3), (6, 5), (6, 7), (5, 3), (5, 5), (5, 7), (4, 4), (4, 5), (4, 7),
            (3, 4), (3, 5), (3, 7), (2, 5), (2, 7), (2, 8), (1, 5), (1, 7), (1, 8),
        ]

    def test_3nps_needs_seven_notes(self):
        with pytest.raises(TheorySpecError):
            shapes.three_nps(scale_pcs("A", "pentatonic-minor"), 5)

    def test_a_minor_pentatonic_box_1(self):
        box = [(6, 5), (6, 8), (5, 5), (5, 7), (4, 5), (4, 7), (3, 5), (3, 7), (2, 5), (2, 8), (1, 5), (1, 8)]
        pcs = scale_pcs("A", "pentatonic-minor")
        assert _frets(shapes.position_box(pcs, 5)) == box
        assert _frets(shapes.caged_box(pcs, "A", "E")) == box

    def test_window_plays_a_shared_pitch_on_the_lower_string(self):
        notes = shapes.window([7], 0, 5, [3, 2])  # G: G string open and... B string has no G below fret 8
        assert _frets(notes) == [(3, 0)]
        notes = shapes.window([4], 0, 9, [3, 2])  # E4 is G string 9 and B string 5: keep the G string
        assert (2, 5) not in _frets(notes) and (3, 9) in _frets(notes)

    def test_a_minor_triad_sweep_on_the_top_three_strings(self):
        assert _frets(shapes.string_set_arpeggio([9, 0, 4], [3, 2, 1], 5)) == [(3, 5), (2, 5), (1, 5)]

    def test_c_major_triad_first_inversion_shape(self):
        assert _frets(shapes.string_set_arpeggio([0, 4, 7], [3, 2, 1], 7)) == [(3, 9), (2, 8), (1, 8)]

    def test_chromatic_spider(self):
        assert _frets(shapes.chromatic("1324", 5, [6, 5])) == [(6, 5), (6, 7), (6, 6), (6, 8), (5, 5), (5, 7), (5, 6), (5, 8)]

    @pytest.mark.parametrize("pattern", ["1235", "1123", "abcd"])
    def test_chromatic_rejects_bad_patterns(self, pattern):
        with pytest.raises(TheorySpecError):
            shapes.chromatic(pattern, 5, [6])


class TestSequences:
    _NOTES = [Note(6, f) for f in range(5)]

    def test_thirds(self):
        assert [n.fret for n in sequences.apply(self._NOTES, "3rds", "up")] == [0, 2, 1, 3, 2, 4]

    def test_groups_of_three(self):
        assert [n.fret for n in sequences.apply(self._NOTES, "groups-3", "up")] == [0, 1, 2, 1, 2, 3, 2, 3, 4]

    def test_up_down_plays_the_top_once(self):
        assert [n.fret for n in sequences.apply(self._NOTES, "straight", "up-down")] == [0, 1, 2, 3, 4, 3, 2, 1, 0]

    def test_down(self):
        assert [n.fret for n in sequences.apply(self._NOTES, "straight", "down")] == [4, 3, 2, 1, 0]


class TestSpec:
    def test_parses_with_defaults(self):
        spec = parse_spec(_spec(kind="scale", key="A", scale="dorian", system="3nps", position=5))
        assert (spec.sequence, spec.direction, spec.subdivision, spec.tempo) == ("straight", "up", "8ths", 80)

    def test_semicolons_separate_keys_on_one_line(self):
        assert parse_spec("kind: scale; key: F#; scale: major; position: 2").fields["key"] == "F#"

    @pytest.mark.parametrize("text", [
        "key: A",
        "kind: song",
        _spec(kind="scale", key="A", scale="dorian", colour="blue"),
        _spec(kind="scale", key="A", scale="dorian", tempo=5),
        _spec(kind="scale", key="A", scale="dorian", subdivision="32nds"),
        _spec(kind="scale", key="A", scale="dorian", tuning="drop-d"),
        "kind scale",
    ])
    def test_rejects(self, text):
        with pytest.raises(TheorySpecError):
            parse_spec(text)


class TestRender:
    def test_scale_in_sixteenths_fills_bars_with_rests(self):
        result = render(_spec(kind="scale", key="G", scale="major", system="3nps", position=3, subdivision="16ths", tempo=100))
        assert result.bars == 2 and len(result.notes) == 18
        assert result.alphatex.startswith('\\title "G major, 3nps"\n\\tempo 100\n.\n\\staff {tabs}\n')
        first, second = result.alphatex.split("\n")[4:6]
        assert first.startswith(":16 3.6 5.6 7.6 3.5") and first.endswith(" |")
        assert second == ":16 7.1 8.1 " + " ".join(["r"] * 14)

    def test_triplets_mark_every_beat(self):
        tex = to_alphatex([Note(1, 5)], SUBDIVISIONS["triplets"], 90, "T")
        assert tex.endswith(":8 5.1{tu 3} " + " ".join(["r{tu 3}"] * 11) + "\n")

    def test_progression_changes_arpeggio_on_the_chord_change(self):
        result = render(_spec(kind="arpeggio-progression", chords="Am7 D7 Gmaj7 Cmaj7", beats_per_chord=2,
                              position=5, subdivision="8ths"))
        assert len(result.notes) == 16
        assert [n.chord for n in result.notes[::4]] == ["Am7", "D7", "Gmaj7", "Cmaj7"]
        for index, symbol in enumerate(["Am7", "D7", "Gmaj7", "Cmaj7"]):
            tones = set(parse_chord_symbol(symbol))
            assert all(n.pitch % 12 in tones for n in result.notes[index * 4:index * 4 + 4])
        assert '5.6{ch "Am7"}' in result.alphatex

    def test_progression_starts_each_chord_near_the_last_note(self):
        notes = render(_spec(kind="arpeggio-progression", chords="Am7 D7", beats_per_chord=2, position=5)).notes
        assert abs(notes[4].pitch - notes[3].pitch) <= 2

    def test_arpeggio_on_a_string_set(self):
        notes = render(_spec(kind="arpeggio", key="A", chord="min", strings="3-1", position=5)).notes
        assert _frets(notes) == [(3, 5), (2, 5), (1, 5)]

    def test_arpeggio_needs_a_quality_not_a_symbol(self):
        with pytest.raises(TheorySpecError):
            render(_spec(kind="arpeggio", key="A", chord="Am7", position=5))

    def test_chromatic_up_down(self):
        notes = render(_spec(kind="chromatic", pattern="1234", position=1, strings="6-5", direction="up-down")).notes
        assert [n.fret for n in notes] == [1, 2, 3, 4, 1, 2, 3, 4, 3, 2, 1, 4, 3, 2, 1]

    def test_text_tab(self):
        tab = to_text_tab([Note(6, 5), Note(1, 12)])
        assert tab.splitlines() == ["e|---12-|", "B|------|", "G|------|", "D|------|", "A|------|", "E|-5----|"]


class TestBlocks:
    _MATERIAL = "Play it slow.\n\n```theory\nkind: scale\nkey: A\n```\n\n```alphatex\n:4 5.6\n```\n"

    def test_finds_blocks_by_language(self):
        assert fenced_blocks(self._MATERIAL, "theory") == ["kind: scale\nkey: A\n"]
        assert first_block(self._MATERIAL, "alphatex") == ":4 5.6\n"
        assert first_block("no blocks", "theory") is None
        assert fenced_blocks(None, "theory") == []


class TestItemMaterial:
    _GOOD = "```theory\nkind: scale\nkey: A\nscale: dorian\nsystem: 3nps\nposition: 5\n```"

    def test_a_valid_spec_is_accepted(self):
        assert StudyPlanItemCreate(description="Dorian", material=self._GOOD).material == self._GOOD

    def test_a_bad_spec_is_refused_on_create_and_update(self):
        bad = "```theory\nkind: scale\nkey: H\nscale: dorian\nposition: 5\n```"
        with pytest.raises(ValidationError, match="theory block 1"):
            StudyPlanItemCreate(description="Dorian", material=bad)
        with pytest.raises(ValidationError):
            StudyPlanItemUpdate(material=bad)


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app)


class TestRenderRoute:
    def test_renders(self, client):
        response = client.post("/music/theory/render", json={"spec": "kind: scale; key: A; scale: dorian; position: 5"}, headers=AUTH)
        assert response.status_code == 200
        body = response.json()
        assert body["bars"] == 2 and body["notes"] > 8 and body["alphatex"].startswith("\\title")

    def test_bad_spec_is_422_with_the_reason(self, client):
        response = client.post("/music/theory/render", json={"spec": "kind: song"}, headers=AUTH)
        assert response.status_code == 422 and "kind must be one of" in response.json()["detail"]

    def test_requires_auth(self, client):
        assert client.post("/music/theory/render", json={"spec": "kind: scale"}).status_code == 403
