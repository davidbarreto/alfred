from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.assistant.commands.handlers.contact import handle_contact
from app.features.organizer.contacts.schemas import ContactCard


@pytest.fixture
def mock_service():
    service = AsyncMock()
    service.get_contacts = AsyncMock(return_value=[])
    return service


class TestHandleContactGet:
    async def test_returns_contact_when_found(self, mock_service):
        contact = MagicMock()
        contact.model_dump.return_value = {"id": 1, "name": "Test Person"}
        mock_service.get_contact = AsyncMock(return_value=contact)

        result = await handle_contact("get", {"id": "1"}, mock_service)

        mock_service.get_contact.assert_awaited_once_with(1)
        assert result == {"id": 1, "name": "Test Person"}

    async def test_raises_404_when_not_found(self, mock_service):
        mock_service.get_contact = AsyncMock(return_value=None)

        with pytest.raises(HTTPException) as exc_info:
            await handle_contact("get", {"id": "999"}, mock_service)
        assert exc_info.value.status_code == 404


class TestHandleContactList:
    async def test_lists_with_default_filters(self, mock_service):
        await handle_contact("list", {}, mock_service)

        called_filters = mock_service.get_contacts.call_args.args[0]
        assert called_filters.limit == 1000
        assert called_filters.offset == 0
        assert called_filters.relationship is None


class TestHandleContactByName:
    @pytest.mark.parametrize("command", ["search", "birthday"])
    async def test_looks_the_name_up_as_of_today(self, mock_service, command):
        mock_service.find_by_name = AsyncMock(
            return_value=[ContactCard(id=1, name="Борис", phone="+10000000001")]
        )

        with patch("app.assistant.commands.handlers.contact.local_today", return_value=date(2026, 3, 1)):
            result = await handle_contact(command, {"query": " Boris "}, mock_service)

        mock_service.find_by_name.assert_awaited_once_with("Boris", date(2026, 3, 1))
        assert result[0]["name"] == "Борис"

    async def test_birthday_keeps_only_the_matches_that_have_one(self, mock_service):
        mock_service.find_by_name = AsyncMock(
            return_value=[
                ContactCard(id=1, name="Casey Shop", phone="+10000000001"),
                ContactCard(id=2, name="Casey Doe", phone=None, next_birthday=date(2026, 11, 30), days_left=9, turning=7),
            ]
        )

        result = await handle_contact("birthday", {"query": "Casey"}, mock_service)

        assert [c["name"] for c in result] == ["Casey Doe"]

    async def test_birthday_keeps_every_match_when_none_has_one(self, mock_service):
        mock_service.find_by_name = AsyncMock(
            return_value=[ContactCard(id=1, name="Casey Shop", phone=None), ContactCard(id=2, name="Casey Café", phone=None)]
        )

        result = await handle_contact("birthday", {"query": "Casey"}, mock_service)

        assert len(result) == 2

    @pytest.mark.parametrize("arguments", [{}, {"query": None}, {"query": "  "}])
    async def test_refuses_a_missing_name(self, mock_service, arguments):
        with pytest.raises(HTTPException) as exc_info:
            await handle_contact("birthday", arguments, mock_service)
        assert exc_info.value.status_code == 400


class TestHandleContactBirthdays:
    @pytest.mark.parametrize(
        "arguments, expected",
        [
            ({}, ("week", None)),
            ({"period": None, "relationship": None}, ("week", None)),
            ({"period": "Today", "relationship": "friends"}, ("today", "friend")),
            ({"period": "month", "relationship": "relatives"}, ("month", "relative")),
            ({"period": "month", "relationship": "Close Friends"}, ("month", "close_friend")),
            ({"period": "month", "relationship": "kids"}, ("month", "kid")),
        ],
    )
    async def test_passes_period_and_relationship(self, mock_service, arguments, expected):
        mock_service.get_birthdays = AsyncMock(return_value=[])

        with patch("app.assistant.commands.handlers.contact.local_today", return_value=date(2026, 3, 1)):
            await handle_contact("birthdays", arguments, mock_service)

        mock_service.get_birthdays.assert_awaited_once_with(date(2026, 3, 1), *expected)

    @pytest.mark.parametrize("arguments", [{"period": "year"}, {"relationship": "enemies"}])
    async def test_refuses_unknown_values(self, mock_service, arguments):
        with pytest.raises(HTTPException) as exc_info:
            await handle_contact("birthdays", arguments, mock_service)
        assert exc_info.value.status_code == 400


class TestHandleContactUnknown:
    async def test_raises_400_for_unknown_command(self, mock_service):
        with pytest.raises(HTTPException) as exc_info:
            await handle_contact("delete", {}, mock_service)
        assert exc_info.value.status_code == 400
