from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from freezegun import freeze_time

from app.assistant.commands.executor import execute
from app.assistant.commands.handlers.focus import handle_focus
from app.assistant.commands.resolver import _resolve_fragment
from app.features.core.working_memory.schemas import WorkingMemoryFilters, WorkingMemoryRead
from app.shared.utils.timezone import local_timezone

_NOW = "2026-03-10 12:00:00"


def _item(**overrides) -> WorkingMemoryRead:
    fields = {
        "id": 3, "key": "focus:week", "value": "Interview prep first",
        "expires_at": datetime(2026, 3, 15, 12, tzinfo=timezone.utc), "created_at": datetime(2026, 3, 10, tzinfo=timezone.utc),
    }
    return WorkingMemoryRead(**{**fields, **overrides})


@pytest.fixture
def mock_service():
    service = AsyncMock()
    service.list.return_value = [_item()]
    service.upsert.return_value = _item()
    return service


async def _status_of(command, arguments, service) -> int:
    with pytest.raises(HTTPException) as exc_info:
        await handle_focus(command, arguments, service)
    return exc_info.value.status_code


@freeze_time(_NOW)
class TestSet:
    async def test_writes_a_focus_key_with_its_expiry(self, mock_service):
        result = await handle_focus(
            "set", {"name": "Week", "content": " Interview prep first ", "expires_days": "5"}, mock_service
        )

        data = mock_service.upsert.call_args.args[0]
        assert (data.key, data.value) == ("focus:week", "Interview prep first")
        assert data.expires_at == datetime(2026, 3, 15, 12, tzinfo=timezone.utc)
        assert (result["name"], result["content"]) == ("week", "Interview prep first")

    async def test_a_bare_date_lasts_through_that_day(self, mock_service):
        await handle_focus("set", {"name": "mode", "content": "Low energy", "expires_at": "2026-03-10"}, mock_service)

        assert mock_service.upsert.call_args.args[0].expires_at == datetime(2026, 3, 11, tzinfo=local_timezone())

    async def test_accepts_the_full_key_as_name(self, mock_service):
        await handle_focus("set", {"name": "focus:trip", "content": "Pack", "expires_days": "1"}, mock_service)

        assert mock_service.upsert.call_args.args[0].key == "focus:trip"

    @pytest.mark.parametrize(
        "changes",
        [
            {"name": ""},
            {"name": "language:pending"},
            {"name": "two words"},
            {"content": " "},
            {"content": "x" * 301},
            {"expires_days": ""},
            {"expires_days": "0"},
            {"expires_days": "32"},
            {"expires_days": "", "expires_at": "none"},
            {"expires_days": "", "expires_at": "2026-03-09"},
            {"expires_days": "", "expires_at": "2026-06-01"},
            {"expires_at": "2026-03-12"},
        ],
    )
    async def test_bad_input_is_400(self, mock_service, changes):
        arguments = {"name": "week", "content": "Interview prep", "expires_days": "5", **changes}

        assert await _status_of("set", arguments, mock_service) == 400
        mock_service.upsert.assert_not_called()


class TestList:
    async def test_lists_only_active_focus_items(self, mock_service):
        result = await handle_focus("list", {}, mock_service)

        mock_service.list.assert_awaited_once_with(WorkingMemoryFilters(key_prefix="focus", expired="active"))
        expires_at = datetime(2026, 3, 15, 12, tzinfo=timezone.utc).astimezone(local_timezone()).isoformat()
        assert result == [{"name": "week", "content": "Interview prep first", "expires_at": expires_at}]


class TestClear:
    async def test_deletes_the_named_focus(self, mock_service):
        assert await handle_focus("clear", {"name": "week"}, mock_service) == {"name": "week", "cleared": True}

        mock_service.list.assert_awaited_once_with(WorkingMemoryFilters(key="focus:week", expired="active"))
        mock_service.delete.assert_awaited_once_with(3)

    async def test_unknown_name_is_404(self, mock_service):
        mock_service.list.return_value = []

        assert await _status_of("clear", {"name": "trip"}, mock_service) == 404
        mock_service.delete.assert_not_called()


async def test_unknown_command_is_400(mock_service):
    assert await _status_of("delete", {}, mock_service) == 400


async def test_executor_routes_to_the_focus_handler(mock_service):
    result = await execute("focus", "list", {}, *[AsyncMock()] * 8, working_memory_service=mock_service)

    assert result[0]["name"] == "week"


def test_typed_command_keeps_the_text_as_written():
    detail = _resolve_fragment("/focusset", ["week", "Finish", "it", "by", "tomorrow", "--expires_days", "5"])

    assert (detail.type, detail.command) == ("focus", "set")
    assert detail.args == {"name": "week", "content": "Finish it by tomorrow", "expires_days": "5"}


def test_plain_focus_still_asks_for_a_recommendation():
    detail = _resolve_fragment("/focus", [])

    assert (detail.type, detail.command) == ("assistant", "focus")
