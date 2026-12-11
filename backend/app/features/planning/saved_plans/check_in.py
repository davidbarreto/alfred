import logging
from datetime import date, datetime

from app.features.planning.saved_plans.schemas import (
    CheckInMessage,
    CheckInTapResult,
    PlanBlockRead,
    SavedDayPlanRead,
)
from app.features.planning.saved_plans.service import SavedPlanNotFoundError, SavedPlanService, SavedPlanValidationError
from app.shared.utils.timezone import local_now, local_today

logger = logging.getLogger(__name__)

# Blocks the check-in asks about; events, meals, transport and breaks happen on their own.
CHECK_IN_KINDS = ("task", "work", "activity", "study_item", "routine_block", "routine_step", "other")
MAX_BUTTONS = 30
_LABEL_MAX = 40
_PREFIX = "pc"


def _is_asked(block: PlanBlockRead, now: datetime) -> bool:
    return block.kind in CHECK_IN_KINDS and datetime.fromisoformat(block.start) <= now


def _asked(plan: SavedDayPlanRead, now: datetime) -> list[tuple[int, PlanBlockRead]]:
    """(index in the plan, block) for every block the check-in covers, in start order."""
    rows = [(index, block) for index, block in enumerate(plan.items) if _is_asked(block, now)]
    return sorted(rows, key=lambda row: datetime.fromisoformat(row[1].start))


def _label(block: PlanBlockRead) -> str:
    mark = "✅ " if block.done else "❌ " if block.missed else ""
    label = f"{mark}{block.start[11:16]} {block.title}"
    return label if len(label) <= _LABEL_MAX else label[: _LABEL_MAX - 1].rstrip() + "…"


def build_keyboard(plan_id: int, rows: list[tuple[int, PlanBlockRead]]) -> dict:
    """The inline keyboard: one button per block (callback `pc;<plan>;<index>`), then Rest done and Skip."""
    buttons = [
        [{"text": _label(block), "callback_data": f"{_PREFIX};{plan_id};{index}"}] for index, block in rows[:MAX_BUTTONS]
    ]
    buttons.append([
        {"text": "✅ Rest done", "callback_data": f"{_PREFIX};{plan_id};rest"},
        {"text": "Skip", "callback_data": f"{_PREFIX};{plan_id};skip"},
    ])
    return {"inline_keyboard": buttons}


def parse_callback(data: str) -> tuple[int, str]:
    """`pc;<plan_id>;<index|rest|skip>` -> (plan_id, action); raises SavedPlanValidationError on anything else."""
    parts = data.split(";")
    if len(parts) != 3 or parts[0] != _PREFIX or not parts[1].isdigit():
        raise SavedPlanValidationError(f"Not a check-in callback: {data!r}")
    action = parts[2]
    if action not in ("rest", "skip") and not action.isdigit():
        raise SavedPlanValidationError(f"Not a check-in callback: {data!r}")
    return int(parts[1]), action


def _text(plan: SavedDayPlanRead, rows: list[tuple[int, PlanBlockRead]]) -> str:
    done = sum(1 for _, block in rows if block.done)
    text = (
        f"Plan check-in for {plan.plan_date.strftime('%a')} {plan.plan_date.day} {plan.plan_date.strftime('%b')}: "
        f"{len(rows)} blocks, {done} already done. Tap what you didn't do, then Rest done."
    )
    if len(rows) > MAX_BUTTONS:
        text += f" +{len(rows) - MAX_BUTTONS} more on /plan."
    return text


def _summary(plan: SavedDayPlanRead, rows: list[tuple[int, PlanBlockRead]]) -> str:
    done = sum(1 for _, block in rows if block.done)
    missed = sum(1 for _, block in rows if block.missed)
    return f"{plan.plan_date.strftime('%a')} {plan.plan_date.day} {plan.plan_date.strftime('%b')}: ✅ {done} done · ❌ {missed} missed"


class CheckInService:
    """The evening "what did you not do" message, built from the day's active saved plan."""

    def __init__(self, plans: SavedPlanService) -> None:
        self._plans = plans

    async def get(self, on_date: date | None = None) -> CheckInMessage:
        on_date = on_date or local_today()
        active = await self._plans.get_saved(on_date, on_date)
        plan = active[0] if active else None
        rows = _asked(plan, local_now()) if plan else []
        if not rows:
            return CheckInMessage(plan_date=on_date)
        return CheckInMessage(
            plan_id=plan.id, plan_date=on_date, text=_text(plan, rows),
            reply_markup=build_keyboard(plan.id, rows), empty=False,
        )

    async def tap(self, data: str) -> CheckInTapResult:
        plan_id, action = parse_callback(data)
        try:
            plan = await self._plans.get_plan(plan_id)
        except SavedPlanNotFoundError:
            return CheckInTapResult(text="This plan no longer exists.", toast="Plan not found", closed=True)
        if plan.archived_at is not None:
            # The plan was edited after the message went out: an index may now point at another block.
            logger.info("Check-in tap on a replaced plan version: id=%d date=%s", plan_id, plan.plan_date)
            return await self._refreshed(plan.plan_date, "Plan changed, list refreshed")

        now = local_now()
        if action == "skip":
            return CheckInTapResult(text="Check-in skipped", toast="Skipped", closed=True)
        if action == "rest":
            for index, block in _asked(plan, now):
                if not block.done and not block.missed:
                    plan = await self._plans.set_block_done(plan_id, index, True)
            rows = _asked(plan, now)
            logger.info("Check-in closed: plan=%d date=%s asked=%d", plan_id, plan.plan_date, len(rows))
            return CheckInTapResult(text=_summary(plan, rows), toast="Saved", closed=True)

        index = int(action)
        if index >= len(plan.items) or plan.items[index].kind not in CHECK_IN_KINDS:
            raise SavedPlanNotFoundError(f"Saved plan {plan_id} has no check-in block {index}")
        block = plan.items[index]
        # unflagged -> missed, missed -> unflagged, done -> missed
        plan = await self._plans.set_block_missed(plan_id, index, not block.missed)
        return self._render(plan, now, "Marked missed" if not block.missed else "Unmarked")

    async def _refreshed(self, on_date: date, toast: str) -> CheckInTapResult:
        message = await self.get(on_date)
        if message.empty:
            return CheckInTapResult(text="Nothing left to check in.", toast=toast, closed=True)
        return CheckInTapResult(text=message.text, reply_markup=message.reply_markup, toast=toast)

    @staticmethod
    def _render(plan: SavedDayPlanRead, now: datetime, toast: str) -> CheckInTapResult:
        rows = _asked(plan, now)
        return CheckInTapResult(text=_text(plan, rows), reply_markup=build_keyboard(plan.id, rows), toast=toast)
