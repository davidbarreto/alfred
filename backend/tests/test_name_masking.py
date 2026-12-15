from unittest.mock import AsyncMock, patch

import pytest

from app.assistant.intents import name_masking
from app.assistant.intents.intent_examples import PLACEHOLDER_BY_KIND
from app.shared.utils import name_index
from app.shared.utils.name_index import build_name_index, invalidate_name_index

P, S, C = PLACEHOLDER_BY_KIND["person"], PLACEHOLDER_BY_KIND["place"], PLACEHOLDER_BY_KIND["city"]


@pytest.fixture(autouse=True)
def _clean_cache():
    invalidate_name_index()
    yield
    invalidate_name_index()


def _variants(text: str, persons=(), places=(), cities=()) -> list[str]:
    index = build_name_index(
        {"person": list(persons), "place": list(places), "city": list(cities)},
        min_word_length={"place": 5, "city": 4},
    )
    return name_masking.mask_variants(text, index)


def _mask(text: str, *persons: str) -> str:
    variants = _variants(text, persons=persons)
    return variants[0] if variants else text


class TestPersons:
    def test_replaces_a_possessive_name_and_keeps_the_suffix(self):
        assert _mask("When is Kenai's birthday?", "Kenai Doe") == f"When is {P}'s birthday?"

    def test_lowercase_typed_text_matches(self):
        assert _mask("when is kenai's birthday", "Kenai Doe") == f"when is {P}'s birthday"

    def test_cyrillic_name_matches_latin_contact(self):
        assert _mask("Когда день рождения у Вера", "Vera Doe") == f"Когда день рождения у {P}"

    def test_latin_text_matches_cyrillic_contact(self):
        assert _mask("Call Vera tomorrow", "Вера Иванова") == f"Call {P} tomorrow"

    def test_full_name_is_one_unit(self):
        assert _mask("When is Igor Smith birthday", "Igor Smith") == f"When is {P} birthday"

    def test_first_and_last_of_a_longer_name_is_one_unit(self):
        assert _mask("Call Igor Smith", "Igor Paul Smith") == f"Call {P}"

    def test_two_names_both_replaced(self):
        assert _mask("Kenai and Boris", "Kenai Doe", "Boris Roe") == f"{P} and {P}"

    def test_fuzzy_spelling_only_after_a_name_lead_word(self):
        assert _mask("When is Kenoi's birthday", "Kenai Doe") == f"When is {P}'s birthday"
        assert _mask("Call Kenoi tomorrow", "Kenai Doe") == f"Call {P} tomorrow"
        assert _mask("Kenoi is great", "Kenai Doe") == "Kenoi is great"

    def test_unrelated_text_has_no_variants(self):
        assert _variants("Add a task to buy milk", persons=["Kenai Doe"]) == []

    def test_short_words_are_not_names(self):
        assert _variants("Add it to my list", persons=["Al Po"]) == []

    def test_no_names_means_no_variants(self):
        assert _variants("When is Kenai's birthday?") == []

    def test_a_contact_called_like_the_placeholder_changes_nothing(self):
        assert _variants(f"When is {P}'s birthday?", persons=[P]) == []


class TestPlacesAndCities:
    def test_a_city_is_replaced_by_the_city_placeholder(self):
        assert _variants("Weather in Faro tomorrow", cities=["Faro"]) == [f"Weather in {C} tomorrow"]

    def test_a_multi_word_place_is_one_unit(self):
        assert _variants("Dinner at Trattoria Rossi", places=["Trattoria Rossi"]) == [f"Dinner at {S}"]

    def test_one_word_of_a_multi_word_place_is_not_a_name(self):
        assert _variants("A doce day", places=["Pingo Doce"]) == []

    def test_short_single_word_places_are_skipped(self):
        assert _variants("Going to Zara", places=["Zara"]) == []
        assert _variants("Going to Marcos", places=["Marcos"]) == [f"Going to {S}"]

    def test_a_name_that_is_a_contact_and_a_place_has_a_second_variant(self):
        variants = _variants("Is Carolina open today?", persons=["Carolina Doe"], places=["Carolina"])
        assert variants == [f"Is {P} open today?", f"Is {S} open today?"]

    def test_one_variant_when_no_name_is_ambiguous(self):
        assert len(_variants("Call Kenai at Trattoria Rossi", persons=["Kenai"], places=["Trattoria Rossi"])) == 1


class TestLoader:
    @pytest.mark.asyncio
    async def test_home_work_and_generic_single_word_places_are_not_indexed(self):
        places = [("Casa", "home"), ("Office", "other"), ("Gym", "gym"), ("Trattoria Rossi", "restaurant"),
                  ("Marcos", "shop"), ("Acme HQ", "work")]
        with patch.object(name_masking, "PlaceRepository") as place_repo, patch.object(
            name_masking, "ContactRepository"
        ) as contact_repo, patch.object(name_masking, "CityRepository") as city_repo:
            place_repo.return_value.active_names_and_kinds = AsyncMock(return_value=places)
            contact_repo.return_value.get_all_names = AsyncMock(return_value=["Kenai Doe"])
            city_repo.return_value.names = AsyncMock(return_value=["Faro"])
            index = await name_masking._load_index(AsyncMock())

        assert "casa" not in index.words and "office" not in index.words and "gym" not in index.words
        assert ("tratoria", "rosi") in index.runs
        assert index.words["marcos"] == frozenset({"place"})
        assert index.words["faro"] == frozenset({"city"})
        assert index.words["kenai"] == frozenset({"person"})

    @pytest.mark.asyncio
    async def test_mask_names_returns_no_variants_without_any_name(self):
        with patch.object(name_masking, "_load_index", new=AsyncMock(return_value=build_name_index({}))):
            assert await name_masking.mask_names("anything", AsyncMock()) == []


class TestIndexCache:
    @pytest.mark.asyncio
    async def test_names_are_loaded_once_until_invalidated(self):
        load = AsyncMock(return_value=build_name_index({"person": ["Kenai Doe"]}))
        await name_index.get_name_index(load)
        await name_index.get_name_index(load)
        assert load.await_count == 1
        invalidate_name_index()
        await name_index.get_name_index(load)
        assert load.await_count == 2


class TestBuildIndex:
    def test_short_names_are_skipped(self):
        index = build_name_index({"person": ["Al", "Kenai Doe"]})
        assert "al" not in index.words
        assert "kenai" in index.words
        assert ("kenai", "doe") in index.runs
