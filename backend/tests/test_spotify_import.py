from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.features.culture.imports import oauth_state, service as import_module
from app.features.culture.imports.rules import artist_signals
from app.features.culture.imports.schemas import ImportResult, SpotifyStatus
from app.features.culture.imports.service import SpotifyImportService, SpotifyNotConfiguredError, SpotifyStateError
from app.features.culture.settings.schemas import CultureSettingsRead
from app.integrations.spotify.client import (
    SpotifyArtist, SpotifyClient, SpotifyError, SpotifyReconnectError, SpotifyTokens,
)

AUTH = {"Authorization": "Bearer test-api-token"}


def _artist(name, id=None):
    return SpotifyArtist(id=id or name.lower(), name=name)


class TestRules:
    def test_followed_or_top_in_two_ranges_is_confirmed(self):
        signals = artist_signals(
            [_artist("Followed")], [[_artist("Twice"), _artist("Once")], [_artist("Twice")], []], [_artist("Saved")] * 9,
        )
        by_name = {s.name: s for s in signals}
        assert {n: s.state for n, s in by_name.items()} == {
            "Followed": "confirmed", "Twice": "confirmed", "Once": "suggested", "Saved": "suggested",
        }
        assert (by_name["Followed"].score, by_name["Saved"].score) == (Decimal(10), Decimal(4))
        assert signals[0].name in ("Followed", "Twice")

    def test_the_same_name_is_one_artist_and_one_range_counts_once(self):
        signals = artist_signals([], [[_artist("Mísia", "a"), _artist("Misia", "b")], [], []], [])
        assert len(signals) == 1 and signals[0].state == "suggested" and signals[0].score == Decimal(5)


class TestState:
    def test_a_fresh_state_is_valid_and_a_forged_or_old_one_is_not(self):
        state = oauth_state.new_state("key")
        assert oauth_state.valid_state(state, "key")
        assert not oauth_state.valid_state(state, "other")
        assert not oauth_state.valid_state("garbage", "key")
        assert not oauth_state.valid_state("1.é.é", "key")
        with patch.object(oauth_state.time, "time", return_value=oauth_state.time.time() + 601):
            assert not oauth_state.valid_state(state, "key")


def _response(status, body):
    return httpx.Response(status, json=body, request=httpx.Request("GET", "https://example.com"))


class TestSpotifyClient:
    def _client(self, *responses):
        client = SpotifyClient("id", "secret")
        client._send = AsyncMock(side_effect=list(responses))
        return client

    def test_authorize_url_carries_scopes_and_state(self):
        url = SpotifyClient("id", "secret").authorize_url("https://example.com/cb", "abc")
        assert "state=abc" in url and "user-follow-read" in url and "secret" not in url

    async def test_invalid_grant_asks_to_reconnect(self):
        with pytest.raises(SpotifyReconnectError):
            await self._client(_response(400, {"error": "invalid_grant"})).refresh("old")

    async def test_other_errors_are_spotify_errors(self):
        with pytest.raises(SpotifyError):
            await self._client(_response(429, {})).refresh("old")

    async def test_pages_are_followed(self):
        client = self._client(
            _response(200, {"artists": {"items": [{"id": "1", "name": "A"}], "next": "https://example.com/2"}}),
            _response(200, {"artists": {"items": [{"id": "2", "name": "B"}, {"id": None, "name": "Local"}], "next": None}}),
        )
        assert [a.name for a in await client.followed_artists("token")] == ["A", "B"]

    async def test_saved_tracks_give_one_artist_per_appearance(self):
        track = {"track": {"artists": [{"id": "1", "name": "A"}]}}
        client = self._client(_response(200, {"items": [track, track, {"track": None}], "next": None}))
        assert len(await client.saved_track_artists("token")) == 2


def _favourite(name, **kw):
    base = dict(normalized_name=name.lower(), state="confirmed", external_id=None, score=None, rating="love")
    base.update(kw)
    return SimpleNamespace(**base)


def _client_mock(followed=(), tokens=SpotifyTokens("access", None)):
    client = AsyncMock()
    client.refresh.return_value = tokens
    client.followed_artists.return_value = list(followed)
    client.top_artists.return_value = []
    client.saved_track_artists.return_value = []
    return client


def _service(client, existing=(), enabled=True):
    service = SpotifyImportService(AsyncMock(), client, "https://example.com/cb", "key")
    service._repo = AsyncMock()
    service._repo.get_favourites_of_kinds.return_value = list(existing)
    service._settings = AsyncMock()
    service._settings.get.return_value = CultureSettingsRead(import_enabled=enabled)
    return service


@pytest.fixture
def tokens():
    with patch.multiple(
        import_module, get_oauth_token=AsyncMock(return_value=SimpleNamespace(refresh_token="stored")),
        upsert_oauth_token=AsyncMock(), delete_oauth_token=AsyncMock(), create_sync_log=AsyncMock(),
    ):
        yield import_module


class TestImport:
    async def test_creates_new_ones_by_rule(self, tokens):
        client = _client_mock(followed=[_artist("New")])
        client.saved_track_artists.return_value = [_artist("Maybe")]
        service = _service(client)

        result = await service.import_favourites()

        new, changed = service._repo.save_import.call_args.args
        assert [(f["name"], f["state"], f["source"]) for f in new] == [
            ("New", "confirmed", "spotify"), ("Maybe", "suggested", "spotify"),
        ]
        assert changed == [] and (result.created, result.confirmed, result.suggested) == (2, 1, 1)
        assert all("rating" not in f and "family" not in f for f in new)

    async def test_never_touches_a_removed_one_or_the_users_rating(self, tokens):
        removed = _favourite("Gone", state="removed")
        rated = _favourite("Rated", state="suggested")
        service = _service(_client_mock(followed=[_artist("Gone"), _artist("Rated")]), [removed, rated])

        result = await service.import_favourites()

        new, changed = service._repo.save_import.call_args.args
        assert new == [] and result.left_removed == 1
        assert [(f, set(c)) for f, c in changed] == [(rated, {"external_id", "score", "state"})]

    async def test_a_renamed_then_removed_artist_is_matched_by_its_id(self, tokens):
        renamed = _favourite("My name for them", state="removed", external_id="gone")
        service = _service(_client_mock(followed=[_artist("Gone")]), [renamed])

        result = await service.import_favourites()

        assert service._repo.save_import.call_args.args == ([], []) and result.left_removed == 1

    async def test_a_weaker_signal_does_not_demote(self, tokens):
        client = _client_mock()
        client.saved_track_artists.return_value = [_artist("Kept")]
        service = _service(client, [_favourite("Kept")])
        await service.import_favourites()
        assert "state" not in service._repo.save_import.call_args.args[1][0][1]

    async def test_stores_a_rotated_token(self, tokens):
        await _service(_client_mock(tokens=SpotifyTokens("access", "rotated"))).import_favourites()
        assert tokens.upsert_oauth_token.await_args.args[1:] == ("spotify", "rotated")

    async def test_rejected_token_is_deleted_and_asks_to_reconnect(self, tokens):
        client = _client_mock()
        client.refresh.side_effect = SpotifyReconnectError("no")
        result = await _service(client).import_favourites()
        assert result.skipped == "reconnect"
        tokens.delete_oauth_token.assert_awaited_once()

    async def test_skips(self, tokens):
        assert (await _service(_client_mock(), enabled=False).import_favourites()).skipped == "disabled"
        assert (await _service(None).import_favourites()).skipped == "not_configured"
        tokens.get_oauth_token.return_value = None
        assert (await _service(_client_mock()).import_favourites()).skipped == "not_connected"


class TestConnection:
    async def test_callback_with_a_foreign_state_is_refused(self, tokens):
        client = _client_mock()
        with pytest.raises(SpotifyStateError):
            await _service(client).complete_authorization("code", "nope")
        client.exchange_code.assert_not_called()

    async def test_callback_stores_the_refresh_token(self, tokens):
        client = _client_mock()
        client.exchange_code.return_value = SpotifyTokens("a", "r")
        await _service(client).complete_authorization("code", oauth_state.new_state("key"))
        assert tokens.upsert_oauth_token.await_args.args[1:] == ("spotify", "r")

    async def test_disconnect_deletes_token_and_imported_data(self, tokens):
        service = _service(None)
        service._repo.delete_imported.return_value = 3
        assert (await service.disconnect()).deleted_favourites == 3
        service._repo.delete_imported.assert_awaited_once_with("spotify")
        tokens.delete_oauth_token.assert_awaited_once()

    def test_not_configured_without_env(self):
        with pytest.raises(SpotifyNotConfiguredError):
            _service(None).authorize_url()


class TestRoutes:
    @pytest.fixture
    def service(self):
        from app.dependencies import get_spotify_import_service
        from app.main import app

        service = AsyncMock()
        service.status.return_value = SpotifyStatus(configured=True, authorized=False)
        app.dependency_overrides[get_spotify_import_service] = lambda: service
        yield service
        app.dependency_overrides.clear()

    @pytest.fixture
    def client(self):
        from app.main import app
        return TestClient(app)

    def test_status_needs_auth(self, client, service):
        assert client.get("/integration/spotify/status").status_code == 403
        assert client.get("/integration/spotify/status", headers=AUTH).json() == {"configured": True, "authorized": False}

    def test_callback_is_open_and_checks_the_state(self, client, service):
        service.complete_authorization.side_effect = SpotifyStateError("bad")
        assert client.get("/integration/spotify/oauth/callback?code=c&state=s").status_code == 400
        assert client.get("/integration/spotify/oauth/callback?state=s&error=access_denied").status_code == 400

    def test_import(self, client, service):
        service.import_favourites.return_value = ImportResult(source="spotify", created=1)
        assert client.post("/culture/import/spotify", headers=AUTH).json()["created"] == 1
        assert client.post("/culture/import/other", headers=AUTH).status_code == 422
        service.import_favourites.side_effect = SpotifyError("down")
        assert client.post("/culture/import/spotify", headers=AUTH).status_code == 502
