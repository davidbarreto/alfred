"""`--city` / `--country` of a command, resolved to a city id."""
from typing import Any

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import build_model
from app.features.location.cities.schemas import CityCreate, CityFilters
from app.features.location.cities.service import CityService


def _text(arguments: dict[str, Any], key: str) -> str | None:
    value = arguments.get(key)
    return None if value is None else str(value).strip() or None


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


async def city_id_from(arguments: dict[str, Any], cities: CityService, create: bool) -> int | None:
    """The city `--city` names (an id or a name, narrowed by `--country`); None when no city is given.

    An unknown name is created in `--country` when `create`; a name in several countries is refused, never guessed.
    """
    ref, country = _text(arguments, "city"), _text(arguments, "country")
    if ref is None:
        if country is not None:
            raise _bad_request("country only narrows --city: give the city too")
        return None
    if ref.isdigit():
        return int(ref)
    found = await cities.get_cities(CityFilters(country_id=None, q=ref))
    matches = [c for c in found if c.name.lower() == ref.lower()]
    if country:
        matches = [c for c in matches if c.country.name.lower() == country.lower()]
    if len(matches) > 1:
        raise _bad_request(f"{ref} exists in several countries ({', '.join(c.country.name for c in matches)}): add --country")
    if matches:
        return matches[0].id
    if not create:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"City {ref!r} not found")
    if not country:
        raise _bad_request(f"{ref} is a new city: add --country to create it")
    return (await cities.create_city(build_model(CityCreate, name=ref, country=country))).id
