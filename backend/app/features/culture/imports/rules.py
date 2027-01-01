"""What the Spotify signals say about an artist. Pure: no I/O.

Followed, or a top artist in two time ranges or more = a confirmed like; only saved tracks or one range = suggested.
Love, avoid and family are never set from an import.
"""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from app.features.culture.constants import normalize_name
from app.integrations.spotify.client import SpotifyArtist

_CONFIRMING_RANGES = 2
_FOLLOWED_POINTS = 10
_RANGE_POINTS = 5
_MAX_TRACK_POINTS = 4


@dataclass(frozen=True)
class ArtistSignal:
    external_id: str
    name: str
    normalized_name: str
    state: str
    score: Decimal


def artist_signals(
    followed: list[SpotifyArtist], top_ranges: list[list[SpotifyArtist]], saved: list[SpotifyArtist]
) -> list[ArtistSignal]:
    """One signal per artist name, best first."""
    names: dict[str, SpotifyArtist] = {}
    for artist in [*followed, *(a for ranged in top_ranges for a in ranged), *saved]:
        names.setdefault(normalize_name(artist.name), artist)
    followed_names = {normalize_name(a.name) for a in followed}
    ranges = Counter(name for ranged in top_ranges for name in {normalize_name(a.name) for a in ranged})
    tracks = Counter(normalize_name(a.name) for a in saved)

    signals = []
    for name, artist in names.items():
        confirmed = name in followed_names or ranges[name] >= _CONFIRMING_RANGES
        score = (
            (_FOLLOWED_POINTS if name in followed_names else 0)
            + _RANGE_POINTS * ranges[name] + min(tracks[name], _MAX_TRACK_POINTS)
        )
        signals.append(ArtistSignal(
            external_id=artist.id, name=artist.name[:200], normalized_name=name[:200],
            state="confirmed" if confirmed else "suggested", score=Decimal(score),
        ))
    return sorted(signals, key=lambda s: (-s.score, s.normalized_name))
