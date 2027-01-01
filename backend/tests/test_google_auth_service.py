from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.features.core.google_auth import service as module
from app.integrations.google_oauth.client import GoogleTokenExpiredError


@pytest.fixture
def deps(monkeypatch):
    token = AsyncMock(return_value=SimpleNamespace(refresh_token="refresh"))
    delete = AsyncMock()
    verify = AsyncMock()
    repo = AsyncMock()
    repo.list.return_value = []
    monkeypatch.setattr(module, "get_oauth_token", token)
    monkeypatch.setattr(module, "delete_oauth_token", delete)
    monkeypatch.setattr(module.GoogleOAuthClient, "verify", verify)
    monkeypatch.setattr(module, "WorkingMemoryRepository", lambda session: repo)
    return SimpleNamespace(token=token, delete=delete, verify=verify, repo=repo)


def _service(verify: bool = True):
    return module.GoogleAuthService(AsyncMock(), "id", "secret", verify=verify)


async def test_no_token_is_not_authorized(deps):
    deps.token.return_value = None
    assert await _service().is_authorized("google_calendar") is False
    deps.verify.assert_not_awaited()


async def test_working_token_is_checked_and_marked(deps):
    assert await _service().is_authorized("google_calendar") is True
    deps.verify.assert_awaited_once()
    assert deps.repo.upsert.await_args.args[0].key == "google_auth_check:google_calendar"


async def test_checked_today_does_not_call_google(deps):
    deps.repo.list.return_value = [object()]
    assert await _service().is_authorized("google_calendar") is True
    deps.verify.assert_not_awaited()


async def test_expired_token_is_removed(deps):
    deps.verify.side_effect = GoogleTokenExpiredError("google_contacts")
    assert await _service().is_authorized("google_contacts") is False
    assert deps.delete.await_args.args[1] == "google_contacts"
    deps.repo.upsert.assert_not_awaited()


async def test_unreachable_google_keeps_token_and_retries(deps):
    deps.verify.side_effect = httpx.ConnectError("down")
    assert await _service().is_authorized("google_calendar") is True
    deps.delete.assert_not_awaited()
    deps.repo.upsert.assert_not_awaited()


async def test_verification_disabled_only_reads_the_token(deps):
    assert await _service(verify=False).is_authorized("google_calendar") is True
    deps.verify.assert_not_awaited()
