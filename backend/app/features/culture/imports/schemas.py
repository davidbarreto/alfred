from typing import Literal

from pydantic import BaseModel

ImportSource = Literal["spotify"]


class SpotifyStatus(BaseModel):
    # False when the SPOTIFY_* env variables are not set.
    configured: bool
    authorized: bool


class SpotifyDisconnected(BaseModel):
    deleted_favourites: int


class ImportResult(BaseModel):
    source: ImportSource
    # Why nothing was imported; None after an import.
    skipped: Literal["disabled", "not_configured", "not_connected", "reconnect"] | None = None
    created: int = 0
    confirmed: int = 0
    suggested: int = 0
    updated: int = 0
    left_removed: int = 0
    message: str = ""
