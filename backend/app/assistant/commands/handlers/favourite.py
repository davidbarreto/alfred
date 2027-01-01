"""The `favourite` command: what the user likes or avoids, for the events advisor (docs/modules/culture.md)."""
import logging
from typing import Any

from fastapi import HTTPException, status
from pydantic import BaseModel

from app.assistant.commands.handlers._utils import build_model, optional_int, parse_bool, require_int
from app.features.culture.constants import EventCategory, FavouriteKind, FavouriteRating, FavouriteSource
from app.features.culture.favourites.schemas import (
    FavouriteCreate, FavouriteFilters, FavouriteStateFilter, FavouriteUpdate,
)
from app.features.culture.favourites.service import FavouriteService

logger = logging.getLogger(__name__)

_LIST_KEYS = ("kind", "rating", "state", "category", "source", "q")


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _lower(value: Any) -> str | None:
    return str(value).strip().lower() or None if value is not None else None


def _categories(value: Any) -> list[str]:
    return [part.strip().lower() for part in str(value).split(",") if part.strip()]


class _ListArgs(BaseModel):
    kind: FavouriteKind | None = None
    rating: FavouriteRating | None = None
    state: FavouriteStateFilter = "active"
    category: EventCategory | None = None
    source: FavouriteSource | None = None
    q: str | None = None


def _filters(arguments: dict[str, Any]) -> FavouriteFilters:
    given = {
        key: str(arguments[key]).strip() if key == "q" else _lower(arguments[key])
        for key in _LIST_KEYS if arguments.get(key) not in (None, "")
    }
    family = parse_bool(arguments["family"], "family") if arguments.get("family") not in (None, "") else None
    # FavouriteFilters is a plain class, so the values are checked here.
    checks = build_model(_ListArgs, **given)
    return FavouriteFilters(
        **checks.model_dump(), family=family,
        limit=min(max(optional_int(arguments, "limit", 100), 1), 500), offset=0,
    )


def _judgement(arguments: dict[str, Any]) -> dict[str, Any]:
    """The optional rating, family and categories shared by add and rate."""
    fields: dict[str, Any] = {}
    if arguments.get("rating") not in (None, ""):
        fields["rating"] = _lower(arguments["rating"])
    if arguments.get("family") not in (None, ""):
        fields["family"] = parse_bool(arguments["family"], "family")
    if arguments.get("category") not in (None, ""):
        fields["categories"] = _categories(arguments["category"])
    return fields


async def handle_favourite(command: str, arguments: dict[str, Any], service: FavouriteService) -> Any:
    logger.debug("handle_favourite: command=%s args_keys=%s", command, list(arguments.keys()))

    if command == "list":
        return [f.model_dump(mode="json") for f in await service.get_favourites(_filters(arguments))]

    if command == "add":
        name = str(arguments.get("name") or "").strip()
        if not name:
            raise _bad_request("name is required")
        data = build_model(
            FavouriteCreate, kind=_lower(arguments.get("kind")) or "artist", name=name,
            source=_lower(arguments.get("source")) or "manual", **_judgement(arguments),
        )
        return (await service.add_favourite(data)).model_dump(mode="json")

    if command in ("rate", "confirm", "remove"):
        favourite_id = require_int(arguments, "id")
        if command == "remove":
            favourite = await service.remove_favourite(favourite_id)
        else:
            changes = _judgement(arguments) if command == "rate" else {}
            if command == "rate" and not changes:
                raise _bad_request("Give a rating (love, like or avoid), family or category")
            # Judging a suggestion confirms it.
            favourite = await service.update_favourite(
                favourite_id, build_model(FavouriteUpdate, state="confirmed", **changes)
            )
        if favourite is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Favourite {favourite_id} not found")
        return favourite.model_dump(mode="json")

    raise _bad_request(f"Unknown favourite command: {command}")
