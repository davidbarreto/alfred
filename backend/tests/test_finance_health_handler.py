from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.assistant.commands.handlers.finance_health import HEALTH_COMMANDS, handle_finance_health
from app.assistant.commands.registry import COMMAND_DEFINITIONS


def _model(payload):
    model = MagicMock()
    model.model_dump.return_value = payload
    return model


@pytest.fixture
def service():
    return AsyncMock()


def test_every_health_command_is_registered_for_finance_and_kept_out_of_the_telegram_menu():
    from app.api.routes.integrations.telegram import _MENU_COMMANDS
    assert HEALTH_COMMANDS <= set(COMMAND_DEFINITIONS["finance"])
    assert not HEALTH_COMMANDS & set(_MENU_COMMANDS)
    assert all(len(COMMAND_DEFINITIONS["finance"][c]["description"]) <= 200 for c in HEALTH_COMMANDS)


async def test_health_returns_the_checkup(service):
    service.checkup.return_value = _model({"score": 71})
    assert await handle_finance_health("health", {}, service) == {"score": 71}


async def test_snapshot_passes_trimmed_notes(service):
    service.snapshot.return_value = _model({"id": 1})
    await handle_finance_health("health_snapshot", {"notes": "  Suggested X  "}, service)
    assert service.snapshot.await_args.args[0].notes == "Suggested X"


async def test_snapshot_without_notes(service):
    service.snapshot.return_value = _model({"id": 1})
    await handle_finance_health("health_snapshot", {}, service)
    assert service.snapshot.await_args.args[0].notes is None


async def test_snapshot_rejects_very_long_notes(service):
    with pytest.raises(HTTPException) as exc:
        await handle_finance_health("health_snapshot", {"notes": "x" * 2001}, service)
    assert exc.value.status_code == 400


async def test_history_defaults_to_twelve(service):
    service.history.return_value = [_model({"id": 2})]
    assert await handle_finance_health("health_history", {}, service) == [{"id": 2}]
    service.history.assert_awaited_once_with(12)


@pytest.mark.parametrize("limit", ["0", "101"])
async def test_history_limit_is_bounded(service, limit):
    with pytest.raises(HTTPException):
        await handle_finance_health("health_history", {"limit": limit}, service)
