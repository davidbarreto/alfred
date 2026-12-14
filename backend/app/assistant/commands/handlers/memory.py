import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import build_model, parse_bool, parse_int, require_int
from app.features.core.chat_settings.schemas import (
    DEFAULT_MEMORY_DEDUP_THRESHOLD,
    DEFAULT_MEMORY_IMPORTANCE_BUMP,
    DEFAULT_RECALL_LIMIT,
    DEFAULT_RECALL_THRESHOLD,
)
from app.features.core.chat_settings.service import ChatSettingsService
from app.features.core.memories.schemas import MemoryCreate, MemoryFilters, MemoryUpdate
from app.features.core.memories.service import MemoryService
from app.shared.utils.timezone import local_timezone

logger = logging.getLogger(__name__)

_UPDATE_FIELDS = ("content", "topic", "importance")
_MAX_EXPIRES_DAYS = 36500


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _content(arguments: dict[str, Any]) -> str:
    content = str(arguments.get("content") or "").strip()
    if not content:
        raise _bad_request("content is required")
    return content


def _expiry(arguments: dict[str, Any]) -> datetime | None:
    """When the memory stops counting, from `expires_days` or `expires_at`; None when neither gives a date."""
    days = parse_int(arguments.get("expires_days"), "expires_days")
    raw = str(arguments.get("expires_at") or "").strip()
    if days is not None:
        if raw:
            raise _bad_request("Give expires_at or expires_days, not both")
        if not 1 <= days <= _MAX_EXPIRES_DAYS:
            raise _bad_request(f"expires_days must be between 1 and {_MAX_EXPIRES_DAYS}")
        return datetime.now(timezone.utc) + timedelta(days=days)
    if not raw or raw.lower() == "none":
        return None
    try:
        if len(raw) == len("YYYY-MM-DD"):
            next_day = date.fromisoformat(raw) + timedelta(days=1)
            return datetime.combine(next_day, time.min, tzinfo=local_timezone())
        moment = datetime.fromisoformat(raw)
    except ValueError:
        raise _bad_request(f"expires_at must be an ISO date or date-time, got {raw!r}")
    return moment if moment.tzinfo else moment.replace(tzinfo=local_timezone())


def _changes(arguments: dict[str, Any]) -> MemoryUpdate:
    fields: dict[str, Any] = {key: arguments[key] for key in _UPDATE_FIELDS if key in arguments}
    if "content" in fields:
        fields["content"] = _content(arguments)
    if "active" in arguments:
        fields["active"] = parse_bool(arguments["active"], "active")
    expires_at = _expiry(arguments)
    if expires_at is not None or str(arguments.get("expires_at", "")).strip().lower() == "none":
        fields["expires_at"] = expires_at
    if not fields:
        raise _bad_request("Nothing to update: give content, topic, importance, expires_at, expires_days or active")
    return build_model(MemoryUpdate, **fields)


async def _update(service: MemoryService, memory_id: int, changes: MemoryUpdate) -> dict[str, Any]:
    memory = await service.update(memory_id, changes)
    if memory is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Memory {memory_id} not found")
    return memory.model_dump(mode="json")


async def handle_memory(
    command: str,
    arguments: dict[str, Any],
    service: MemoryService,
    chat_settings: ChatSettingsService | None = None,
) -> Any:
    logger.debug("handle_memory: command=%s args_keys=%s", command, list(arguments.keys()))

    if command in ("list", "search"):
        # Forgotten memories only show when asked for.
        active = parse_bool(arguments["active"], "active") if "active" in arguments else True
        semantic = "semantic" in arguments and parse_bool(arguments["semantic"], "semantic")
        query = str(arguments.get("query") or "").strip() if command == "search" else None
        if command == "search" and not query:
            raise _bad_request("query is required")
        filters = MemoryFilters(
            category=arguments.get("category"),
            topic=arguments.get("topic"),
            active=active,
            q=None if semantic else query,
            limit=int(arguments.get("limit", 100)),
        )
        if semantic:
            tuning = await chat_settings.get() if chat_settings is not None else None
            results = await service.semantic_search(
                query,
                filters,
                limit=tuning.recall_limit if tuning else DEFAULT_RECALL_LIMIT,
                threshold=tuning.recall_threshold if tuning else DEFAULT_RECALL_THRESHOLD,
            )
        else:
            results = await service.list(filters)
        return [r.model_dump(mode="json") for r in results]

    if command == "add":
        data = build_model(
            MemoryCreate,
            category=arguments.get("category"),
            content=_content(arguments),
            topic=arguments.get("topic"),
            expires_at=_expiry(arguments),
            **({"importance": arguments["importance"]} if "importance" in arguments else {}),
        )
        tuning = await chat_settings.get() if chat_settings is not None else None
        result = await service.upsert(
            data,
            dedup_threshold=tuning.memory_dedup_threshold if tuning else DEFAULT_MEMORY_DEDUP_THRESHOLD,
            importance_bump=tuning.memory_importance_bump if tuning else DEFAULT_MEMORY_IMPORTANCE_BUMP,
        )
        return result.model_dump(mode="json")

    if command == "update":
        return await _update(service, require_int(arguments, "id"), _changes(arguments))

    if command == "forget":
        return await _update(service, require_int(arguments, "id"), MemoryUpdate(active=False))

    raise _bad_request(f"Unknown memory command: {command}")
