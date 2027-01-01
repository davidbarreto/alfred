import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.features.culture.favourites.repository import FavouriteRepository
from app.features.culture.imports.oauth_state import new_state, valid_state
from app.features.culture.imports.rules import ArtistSignal, artist_signals
from app.features.culture.imports.schemas import ImportResult, SpotifyDisconnected, SpotifyStatus
from app.features.culture.settings.service import CultureSettingsService
from app.integrations.oauth_tokens.repository import delete_oauth_token, get_oauth_token, upsert_oauth_token
from app.integrations.provider_calls.repository import create_sync_log
from app.integrations.spotify.client import TOP_TIME_RANGES, SpotifyClient, SpotifyReconnectError

logger = logging.getLogger(__name__)

_PROVIDER = "spotify"
# A Spotify artist may already be on the list as a band.
_ARTIST_KINDS = ("artist", "band")
_SKIP_MESSAGES = {
    "disabled": "The favourites import is switched off in the settings.",
    "not_configured": "Spotify is not set up on the server.",
    "not_connected": "Spotify is not connected.",
    "reconnect": "Spotify no longer accepts the connection: connect it again on the favourites page.",
}


class SpotifyNotConfiguredError(Exception):
    """The SPOTIFY_* env variables are not set."""


class SpotifyStateError(Exception):
    """The OAuth callback carried a state Alfred did not issue, or an old one."""


def _skipped(reason: str) -> ImportResult:
    logger.info("Spotify import skipped: reason=%s", reason)
    return ImportResult(source=_PROVIDER, skipped=reason, message=_SKIP_MESSAGES[reason])


class SpotifyImportService:
    def __init__(
        self, session: AsyncSession, client: SpotifyClient | None, redirect_uri: str | None, state_key: str
    ) -> None:
        self._session = session
        self._repo = FavouriteRepository(session)
        self._settings = CultureSettingsService(session)
        self._client = client if redirect_uri else None
        self._redirect_uri = redirect_uri or ""
        self._state_key = state_key

    def _configured_client(self) -> SpotifyClient:
        if self._client is None:
            raise SpotifyNotConfiguredError(_SKIP_MESSAGES["not_configured"])
        return self._client

    async def status(self) -> SpotifyStatus:
        token = await get_oauth_token(self._session, _PROVIDER)
        return SpotifyStatus(configured=self._client is not None, authorized=token is not None)

    def authorize_url(self) -> str:
        return self._configured_client().authorize_url(self._redirect_uri, new_state(self._state_key))

    async def complete_authorization(self, code: str, state: str) -> None:
        client = self._configured_client()
        if not valid_state(state, self._state_key):
            logger.warning("Spotify callback rejected: bad or expired state")
            raise SpotifyStateError("The sign-in link expired or is not Alfred's. Start again from the portal.")
        tokens = await client.exchange_code(code, self._redirect_uri)
        if not tokens.refresh_token:
            raise SpotifyReconnectError("Spotify did not return a refresh token; connect again")
        await upsert_oauth_token(self._session, _PROVIDER, tokens.refresh_token)
        logger.info("Spotify connected")

    async def disconnect(self) -> SpotifyDisconnected:
        """Forget the token and what was imported (Spotify's policy asks for the data to go)."""
        await delete_oauth_token(self._session, _PROVIDER)
        deleted = await self._repo.delete_imported(_PROVIDER)
        logger.info("Spotify disconnected: favourites_deleted=%d", deleted)
        return SpotifyDisconnected(deleted_favourites=deleted)

    async def import_favourites(self) -> ImportResult:
        if not (await self._settings.get()).import_enabled:
            return _skipped("disabled")
        if self._client is None:
            return _skipped("not_configured")
        stored = await get_oauth_token(self._session, _PROVIDER)
        if stored is None:
            return _skipped("not_connected")
        try:
            tokens = await self._client.refresh(stored.refresh_token)
        except SpotifyReconnectError:
            await delete_oauth_token(self._session, _PROVIDER)
            return _skipped("reconnect")
        if tokens.refresh_token and tokens.refresh_token != stored.refresh_token:
            await upsert_oauth_token(self._session, _PROVIDER, tokens.refresh_token)

        access = tokens.access_token
        signals = artist_signals(
            await self._client.followed_artists(access),
            [await self._client.top_artists(access, time_range) for time_range in TOP_TIME_RANGES],
            await self._client.saved_track_artists(access),
        )
        result = await self._apply(signals)
        await self._log_call(result)
        return result

    async def _apply(self, signals: list[ArtistSignal]) -> ImportResult:
        existing = {}
        favourites = await self._repo.get_favourites_of_kinds(_ARTIST_KINDS)
        # The id still finds an artist the user renamed.
        by_id = {f.external_id: f for f in favourites if f.external_id}
        for favourite in favourites:
            # A removed entry wins over another of the same name, so it stays removed.
            if favourite.normalized_name not in existing or favourite.state == "removed":
                existing[favourite.normalized_name] = favourite

        result = ImportResult(source=_PROVIDER)
        new, changed = [], []
        for signal in signals:
            favourite = by_id.get(signal.external_id) or existing.get(signal.normalized_name)
            if favourite is None:
                new.append({
                    "kind": "artist", "name": signal.name, "normalized_name": signal.normalized_name,
                    "state": signal.state, "source": _PROVIDER, "external_id": signal.external_id,
                    "score": signal.score,
                })
                result.created += 1
                if signal.state == "confirmed":
                    result.confirmed += 1
                else:
                    result.suggested += 1
                continue
            if favourite.state == "removed":
                result.left_removed += 1
                continue
            # Rating, family and name stay as they are; a state only moves up.
            changes = {}
            if favourite.external_id != signal.external_id:
                changes["external_id"] = signal.external_id
            if favourite.score != signal.score:
                changes["score"] = signal.score
            if favourite.state == "suggested" and signal.state == "confirmed":
                changes["state"] = "confirmed"
                result.confirmed += 1
            if changes:
                changed.append((favourite, changes))
                result.updated += 1
        await self._repo.save_import(new, changed)
        result.message = (
            f"Spotify: {result.created} new ({result.suggested} to confirm), {result.updated} updated."
        )
        logger.info(
            "Spotify import: created=%d confirmed=%d suggested=%d updated=%d left_removed=%d",
            result.created, result.confirmed, result.suggested, result.updated, result.left_removed,
        )
        return result

    async def _log_call(self, result: ImportResult) -> None:
        """Counts only: what the user listens to stays out of the integration log."""
        await create_sync_log(
            self._session, provider=_PROVIDER, operation="import_favourites", entity_type="favourite",
            provider_entity_id=None, status="ok", request_payload=None,
            response_payload=result.model_dump(exclude={"message", "source", "skipped"}), error=None,
        )
        await self._session.commit()
