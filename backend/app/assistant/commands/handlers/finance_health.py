"""Checkup commands of `alfred_finance`: the health score with its warnings and tips, snapshots and their history."""
import logging
from typing import Any

from fastapi import HTTPException, status

from app.assistant.commands.handlers._utils import require_int
from app.features.finance.health.schemas import HealthSnapshotCreate
from app.features.finance.health.service import HealthService

logger = logging.getLogger(__name__)

HEALTH_COMMANDS = frozenset({"health", "health_snapshot", "health_history"})
_MAX_NOTES = 2000


async def handle_finance_health(command: str, arguments: dict[str, Any], service: HealthService) -> Any:
    logger.debug("handle_finance_health: command=%s args_keys=%s", command, list(arguments.keys()))

    if command == "health":
        return (await service.checkup()).model_dump(mode="json")

    if command == "health_snapshot":
        notes = (arguments.get("notes") or "").strip() or None
        if notes is not None and len(notes) > _MAX_NOTES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"--notes is limited to {_MAX_NOTES} characters")
        return (await service.snapshot(HealthSnapshotCreate(notes=notes))).model_dump(mode="json")

    limit = require_int(arguments, "limit") if arguments.get("limit") not in (None, "") else 12
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="--limit must be between 1 and 100")
    return [s.model_dump(mode="json") for s in await service.history(limit)]
