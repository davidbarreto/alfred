from unittest.mock import AsyncMock, patch

import pytest

from app.assistant.intents import name_masking
from app.assistant.intents.intent_examples import PERSON_PLACEHOLDER
from app.features.organizer.contacts import name_index
from app.features.organizer.contacts.name_index import build_name_index, invalidate_name_index


@pytest.fixture(autouse=True)
def _clean_cache():
    invalidate_name_index()
    yield
    invalidate_name_index()


def _index(*names: str):
    return build_name_index(list(names))


async def _mask(text: str, *names: str) -> str:
    index = _index(*names)
    with patch("app.assistant.intents.name_masking.get_name_index", new=AsyncMock(return_value=index)):
        return await name_masking.mask_names(text, AsyncMock())


class TestMasking:
    @pytest.mark.asyncio
    async def test_replaces_a_possessive_name_and_keeps_the_suffix(self):
        assert await _mask("When is Kenai's birthday?", "Kenai Doe") == f"When is {PERSON_PLACEHOLDER}'s birthday?"

    @pytest.mark.asyncio
    async def test_lowercase_typed_text_matches(self):
        assert await _mask("when is kenai's birthday", "Kenai Doe") == f"when is {PERSON_PLACEHOLDER}'s birthday"

    @pytest.mark.asyncio
    async def test_cyrillic_name_matches_latin_contact(self):
        assert await _mask("Когда день рождения у Вера", "Vera Doe") == f"Когда день рождения у {PERSON_PLACEHOLDER}"

    @pytest.mark.asyncio
    async def test_latin_text_matches_cyrillic_contact(self):
        assert await _mask("Call Vera tomorrow", "Вера Иванова") == f"Call {PERSON_PLACEHOLDER} tomorrow"

    @pytest.mark.asyncio
    async def test_full_name_is_one_unit(self):
        assert await _mask("When is Igor Smith birthday", "Igor Smith") == f"When is {PERSON_PLACEHOLDER} birthday"

    @pytest.mark.asyncio
    async def test_first_and_last_of_a_longer_name_is_one_unit(self):
        assert await _mask("Call Igor Smith", "Igor Paul Smith") == f"Call {PERSON_PLACEHOLDER}"

    @pytest.mark.asyncio
    async def test_two_names_both_replaced(self):
        masked = await _mask("Kenai and Boris", "Kenai Doe", "Boris Roe")
        assert masked == f"{PERSON_PLACEHOLDER} and {PERSON_PLACEHOLDER}"

    @pytest.mark.asyncio
    async def test_fuzzy_spelling_only_after_a_name_lead_word(self):
        assert await _mask("When is Kenoi's birthday", "Kenai Doe") == f"When is {PERSON_PLACEHOLDER}'s birthday"
        assert await _mask("Call Kenoi tomorrow", "Kenai Doe") == f"Call {PERSON_PLACEHOLDER} tomorrow"
        assert await _mask("Kenoi is great", "Kenai Doe") == "Kenoi is great"

    @pytest.mark.asyncio
    async def test_unrelated_text_is_returned_unchanged(self):
        assert await _mask("Add a task to buy milk", "Kenai Doe") == "Add a task to buy milk"

    @pytest.mark.asyncio
    async def test_short_words_are_not_names(self):
        assert await _mask("Add it to my list", "Al Po") == "Add it to my list"

    @pytest.mark.asyncio
    async def test_no_contacts_means_no_change(self):
        assert await _mask("When is Kenai's birthday?") == "When is Kenai's birthday?"

    @pytest.mark.asyncio
    async def test_a_contact_called_like_the_placeholder_is_idempotent(self):
        text = f"When is {PERSON_PLACEHOLDER}'s birthday?"
        assert await _mask(text, PERSON_PLACEHOLDER) == text


class TestIndexCache:
    @pytest.mark.asyncio
    async def test_names_are_loaded_once_until_invalidated(self):
        repo = AsyncMock()
        repo.get_all_names = AsyncMock(return_value=["Kenai Doe"])
        with patch("app.features.organizer.contacts.name_index.ContactRepository", return_value=repo):
            await name_index.get_name_index(AsyncMock())
            await name_index.get_name_index(AsyncMock())
            assert repo.get_all_names.await_count == 1
            invalidate_name_index()
            await name_index.get_name_index(AsyncMock())
            assert repo.get_all_names.await_count == 2


class TestBuildIndex:
    def test_blank_and_short_names_are_skipped(self):
        index = _index("Al", "Kenai Doe")
        assert "al" not in index.words
        assert "kenai" in index.words
        assert ("kenai", "doe") in index.runs
