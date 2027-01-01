import logging
from typing import Any, get_args

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import require_int
from app.features.organizer.contacts.notification_settings.schemas import BirthdayRelationship
from app.features.organizer.contacts.schemas import ContactFilters
from app.features.organizer.contacts.service import BIRTHDAY_PERIODS, ContactService, to_card
from app.shared.utils.timezone import local_today

logger = logging.getLogger(__name__)

_RELATIONSHIPS = get_args(BirthdayRelationship)
_ALIASES = {"relatives": "relative", "close friends": "close_friend", "friends": "friend", "kids": "kid"}


async def handle_contact(command: str, arguments: dict[str, Any], service: ContactService) -> Any:
    logger.debug("handle_contact: command=%s args_keys=%s", command, list(arguments.keys()))
    if command == "list":
        filters = ContactFilters(
            limit=int(arguments.get("limit", 1000)),
            offset=int(arguments.get("offset", 0)),
            name=None,
            email=None,
            letter=None,
            has_birthday=None,
            relationship=_relationship(arguments),
        )
        today = local_today()
        return [to_card(c, today).model_dump(mode="json") for c in await service.get_contacts(filters)]

    if command in ("search", "birthday"):
        name = str(arguments.get("query") or "").strip()
        if not name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Which contact? Give a name.")
        cards = await service.find_by_name(name, local_today())
        if command == "birthday":
            # A shop or a relative sharing the name only adds noise when someone's birthday is known.
            cards = [c for c in cards if c.next_birthday is not None] or cards
        return [c.model_dump(mode="json") for c in cards]

    if command == "birthdays":
        period = str(arguments.get("period") or "week").strip().lower()
        if period not in BIRTHDAY_PERIODS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown period: {period}. Use one of: {', '.join(BIRTHDAY_PERIODS)}",
            )
        results = await service.get_birthdays(local_today(), period, _relationship(arguments))
        return [c.model_dump(mode="json") for c in results]

    if command == "get":
        contact_id = require_int(arguments, "id")
        result = await service.get_contact(contact_id)
        if result is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Contact {contact_id} not found")
        return result.model_dump(mode="json")

    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown contact command: {command}")


def _relationship(arguments: dict[str, Any]) -> str | None:
    value = str(arguments.get("relationship") or "").strip().lower()
    if not value:
        return None
    value = _ALIASES.get(value, value)
    if value not in _RELATIONSHIPS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown relationship: {value}. Use one of: {', '.join(_RELATIONSHIPS)}",
        )
    return value
