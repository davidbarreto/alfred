import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import parse_expiry
from app.features.core.working_memory.keys import FOCUS
from app.features.core.working_memory.schemas import WorkingMemoryCreate, WorkingMemoryFilters, WorkingMemoryRead
from app.features.core.working_memory.service import WorkingMemoryService
from app.shared.utils.timezone import local_timezone

logger = logging.getLogger(__name__)

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
_MAX_CONTENT = 300  # every item goes into every chat reply
_MAX_EXPIRES_DAYS = 31  # longer than a month is a memory, not a focus


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _name(arguments: dict[str, Any]) -> str:
    name = str(arguments.get("name") or "").strip().lower().removeprefix(f"{FOCUS}:")
    if not _NAME.fullmatch(name):
        raise _bad_request("name must be one short word such as week, trip or mode (letters, digits, - and _)")
    return name


def _content(arguments: dict[str, Any]) -> str:
    content = str(arguments.get("content") or "").strip()
    if not content:
        raise _bad_request("content is required")
    if len(content) > _MAX_CONTENT:
        raise _bad_request(f"content must be at most {_MAX_CONTENT} characters: keep the long version in a note")
    return content


def _expiry(arguments: dict[str, Any]) -> datetime:
    expires_at = parse_expiry(arguments, max_days=_MAX_EXPIRES_DAYS)
    if expires_at is None:
        raise _bad_request("A focus needs an end: give expires_days or expires_at")
    if expires_at <= datetime.now(timezone.utc):
        raise _bad_request("expires_at is in the past")
    if expires_at > datetime.now(timezone.utc) + timedelta(days=_MAX_EXPIRES_DAYS + 1):  # a bare date ends a day later
        raise _bad_request(f"A focus lasts at most {_MAX_EXPIRES_DAYS} days: save something longer as a memory")
    return expires_at


def _read(item: WorkingMemoryRead) -> dict[str, Any]:
    expires_at = item.expires_at.astimezone(local_timezone()).isoformat() if item.expires_at else None
    return {"name": item.key.removeprefix(f"{FOCUS}:"), "content": item.value, "expires_at": expires_at}


async def handle_focus(command: str, arguments: dict[str, Any], service: WorkingMemoryService) -> Any:
    """The user's current focus: `focus:<name>` items in working memory, the only ones a client may write."""
    logger.debug("handle_focus: command=%s args_keys=%s", command, list(arguments.keys()))

    if command == "set":
        item = await service.upsert(WorkingMemoryCreate(
            key=f"{FOCUS}:{_name(arguments)}", value=_content(arguments), expires_at=_expiry(arguments),
        ))
        return _read(item)

    if command == "list":
        return [_read(item) for item in await service.list(WorkingMemoryFilters(key_prefix=FOCUS, expired="active"))]

    if command == "clear":
        name = _name(arguments)
        items = await service.list(WorkingMemoryFilters(key=f"{FOCUS}:{name}", expired="active"))
        if not items:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No active focus named {name!r}")
        await service.delete(items[0].id)
        return {"name": name, "cleared": True}

    raise _bad_request(f"Unknown focus command: {command}")
