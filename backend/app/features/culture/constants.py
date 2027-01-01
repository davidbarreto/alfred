"""Value sets of the culture module (events advisor). Each feeds the Pydantic types, the CHECK constraints and MCP."""
import unicodedata
from typing import Literal, get_args

FavouriteKind = Literal[
    "artist", "band", "work", "composer", "company", "director", "actor", "venue", "genre", "song",
]
EventCategory = Literal["concert", "orchestra", "opera", "musical", "theatre", "cinema"]
FavouriteRating = Literal["love", "like", "avoid"]
FavouriteState = Literal["suggested", "confirmed", "removed"]
FavouriteSource = Literal["manual", "spotify", "lastfm", "export", "scout"]
EventStatus = Literal["new", "interested", "booked", "dismissed"]
EventSource = Literal["manual", "scout"]

FAVOURITE_KINDS: tuple[str, ...] = get_args(FavouriteKind)
EVENT_CATEGORIES: tuple[str, ...] = get_args(EventCategory)
FAVOURITE_RATINGS: tuple[str, ...] = get_args(FavouriteRating)
FAVOURITE_STATES: tuple[str, ...] = get_args(FavouriteState)
FAVOURITE_SOURCES: tuple[str, ...] = get_args(FavouriteSource)
EVENT_STATUSES: tuple[str, ...] = get_args(EventStatus)
EVENT_SOURCES: tuple[str, ...] = get_args(EventSource)


def normalize_name(name: str) -> str:
    """The form names are compared in: no case, accents or extra spaces ("  Mísia " -> "misia")."""
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def in_clause(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"
