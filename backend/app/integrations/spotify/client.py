"""Spotify Web API: the OAuth code flow and the three reads the favourites import needs. No business logic."""
import logging
import urllib.parse
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

_AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
_TOKEN_URL = "https://accounts.spotify.com/api/token"
_API_URL = "https://api.spotify.com/v1"
SCOPES = ("user-top-read", "user-follow-read", "user-library-read")
TOP_TIME_RANGES = ("short_term", "medium_term", "long_term")
# A stop for paged reads (50 items a page), far above a real library.
_MAX_PAGES = 200


class SpotifyError(Exception):
    """Spotify refused a request or could not be reached."""


class SpotifyReconnectError(SpotifyError):
    """The stored refresh token was rejected (invalid_grant): the user has to connect again."""


@dataclass(frozen=True)
class SpotifyTokens:
    access_token: str
    # Spotify may rotate it; None means the old one stays valid.
    refresh_token: str | None


@dataclass(frozen=True)
class SpotifyArtist:
    id: str
    name: str


def _artists(items: list[dict]) -> list[SpotifyArtist]:
    # Local files have artists without an id.
    return [SpotifyArtist(id=a["id"], name=a["name"]) for a in items if a.get("id") and a.get("name")]


class SpotifyClient:
    def __init__(self, client_id: str, client_secret: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret

    def authorize_url(self, redirect_uri: str, state: str) -> str:
        params = {
            "client_id": self._client_id, "response_type": "code", "redirect_uri": redirect_uri,
            "scope": " ".join(SCOPES), "state": state,
        }
        return f"{_AUTHORIZE_URL}?{urllib.parse.urlencode(params)}"

    async def exchange_code(self, code: str, redirect_uri: str) -> SpotifyTokens:
        return await self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri})

    async def refresh(self, refresh_token: str) -> SpotifyTokens:
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    async def _token(self, data: dict[str, str]) -> SpotifyTokens:
        response = await self._send("POST", _TOKEN_URL, data=data, auth=(self._client_id, self._client_secret))
        if response.status_code == 400 and _error_code(response) == "invalid_grant":
            logger.warning("Spotify rejected the grant: grant_type=%s", data["grant_type"])
            raise SpotifyReconnectError("Spotify rejected the authorization; connect Spotify again")
        body = self._body(response)
        return SpotifyTokens(access_token=body["access_token"], refresh_token=body.get("refresh_token"))

    async def top_artists(self, access_token: str, time_range: str) -> list[SpotifyArtist]:
        url = f"{_API_URL}/me/top/artists?time_range={time_range}&limit=50"
        return _artists(await self._pages(access_token, url, lambda body: body))

    async def followed_artists(self, access_token: str) -> list[SpotifyArtist]:
        url = f"{_API_URL}/me/following?type=artist&limit=50"
        return _artists(await self._pages(access_token, url, lambda body: body["artists"]))

    async def saved_track_artists(self, access_token: str) -> list[SpotifyArtist]:
        """The artists of every saved track, once per track they appear on."""
        tracks = await self._pages(access_token, f"{_API_URL}/me/tracks?limit=50", lambda body: body)
        return _artists([a for item in tracks for a in (item.get("track") or {}).get("artists", [])])

    async def _pages(self, access_token: str, url: str, page_of) -> list[dict]:
        items: list[dict] = []
        headers = {"Authorization": f"Bearer {access_token}"}
        for _ in range(_MAX_PAGES):
            page = page_of(self._body(await self._send("GET", url, headers=headers)))
            items.extend(page["items"])
            url = page.get("next")
            if not url:
                break
        return items

    async def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=20.0) as http:
                return await http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            logger.error("Spotify request failed: %s", type(exc).__name__)
            raise SpotifyError("Spotify could not be reached") from exc

    @staticmethod
    def _body(response: httpx.Response) -> dict:
        if response.is_error:
            logger.error("Spotify API error %s: %s", response.status_code, response.text[:500])
            raise SpotifyError(f"Spotify answered HTTP {response.status_code}")
        return response.json()


def _error_code(response: httpx.Response) -> str | None:
    try:
        return response.json().get("error")
    except ValueError:
        return None
