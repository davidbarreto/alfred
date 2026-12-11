import logging
from datetime import date, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # the planning repository imports every table a block can point at
    from app.features.planning.saved_plans.service import SavedPlanService

logger = logging.getLogger(__name__)


async def mark_block_done(
    saved_plans: "SavedPlanService | None", kind: str, ref_id: int, on_date: date, at: datetime
) -> None:
    """Mark the day plan's block for something that just happened. Never fails the caller: the write it follows
    (completion, log) has already succeeded, so a problem here is only logged."""
    if saved_plans is None:
        return
    try:
        await saved_plans.mark_done_by_ref(kind, ref_id, on_date, at)
    except Exception:
        logger.warning(
            "Day plan block not marked done: kind=%s ref_id=%d date=%s", kind, ref_id, on_date, exc_info=True
        )
