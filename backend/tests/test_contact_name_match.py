import pytest

from app.features.organizer.contacts.name_match import best_matches, fold, search_matches


def _names(function, query, names):
    return function(query, names, key=lambda name: name)


class TestFold:
    @pytest.mark.parametrize(
        "cyrillic, latin",
        [
            ("Никита", "Nikita"),
            ("Дмитрий", "Dmitry"),
            ("Юлия", "Yulia"),
            ("Екатерина", "Yekaterina"),
            ("Наталья", "Natalya"),
            ("Сергей", "Sergey"),
            ("Михаил", "Mikhail"),
            ("Пётр Щукин", "Petr Shchukin"),
            ("Фёдор", "Fyodor"),
            ("Ксения", "Xenia"),
        ],
    )
    def test_cyrillic_and_latin_spellings_fold_together(self, cyrillic, latin):
        assert fold(cyrillic) == fold(latin)

    def test_accents_are_ignored(self):
        assert fold("João Conceição") == fold("Joao Conceicao")

    def test_punctuation_splits_words(self):
        assert fold("Sample -primo") == ["sample", "primo"]


class TestBestMatches:
    def test_latin_query_finds_cyrillic_name(self):
        assert _names(best_matches, "Nikita", ["Никита", "Ольга"]) == ["Никита"]

    def test_whole_word_beats_prefix(self):
        assert _names(best_matches, "Ana", ["Anastasia Example", "Ana Sample"]) == ["Ana Sample"]

    def test_possessive_is_removed(self):
        assert _names(best_matches, "Nikita's", ["Никита"]) == ["Никита"]

    def test_close_spelling_matches_when_nothing_else_does(self):
        assert _names(best_matches, "Aleksander", ["Александр", "Ольга"]) == ["Александр"]

    def test_all_words_must_match(self):
        assert _names(best_matches, "Olga Sample", ["Ольга Example", "Ольга Sample"]) == ["Ольга Sample"]

    def test_different_name_does_not_match(self):
        assert _names(best_matches, "Dima", ["Диана"]) == []

    def test_query_with_no_letters_matches_nothing(self):
        assert _names(best_matches, " - ", ["Никита"]) == []


class TestSearchMatches:
    def test_keeps_every_exact_prefix_and_substring_hit_best_first(self):
        result = _names(search_matches, "ana", ["Joana", "Anastasia", "Ana"])
        assert result == ["Ana", "Anastasia", "Joana"]

    def test_close_matches_only_without_other_hits(self):
        assert _names(search_matches, "Marina", ["Marina", "Maria"]) == ["Marina"]
        assert _names(search_matches, "Marina", ["Maria"]) == ["Maria"]
