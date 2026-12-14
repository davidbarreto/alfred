"""Financial advisor commands of `alfred_finance`: cash flow, emergency fund, loans, goals and goal plans.

Facts live in Alfred (loans, goals, plans, settings); the advisor skill reads them through these commands and writes
only after the user agrees.
"""
import logging
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException, status
from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.assistant.commands.handlers._utils import require_int
from app.features.finance.affordability.service import AffordabilityService
from app.features.finance.goals.schemas import GoalCreate, GoalPlanSet, GoalUpdate
from app.features.finance.goals.service import GoalService
from app.features.finance.loans.schemas import LoanCreate, LoanUpdate
from app.features.finance.loans.service import LoanService
from app.features.finance.planning.service import PlanningService
from app.features.finance.projection.service import ProjectionService
from app.features.finance.projection.simulation import HORIZON_MONTHS
from app.features.finance.upcoming.service import UpcomingService

logger = logging.getLogger(__name__)

PLANNING_COMMANDS = frozenset({
    "cash_flow", "emergency_fund", "loan_add", "loan_list", "loan_update", "loan_projection",
    "goal_add", "goal_list", "goal_update", "goal_plan_set", "goal_plan_get", "projection",
    "upcoming", "wishlist_affordability",
})

_LOAN_FIELDS = (
    "name", "lender", "principal", "annual_rate", "apr", "start_date", "term_months", "monthly_payment",
    "early_repayment_fee_percent", "notes", "balance_left", "balance_as_of", "payment_recurring_id",
    "payment_category_id", "payment_merchant_pattern",
)
_GOAL_FIELDS = ("name", "kind", "target_amount", "target_date", "account_id", "loan_id", "priority", "notes")


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _present(arguments: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    """The given fields that the caller passed; an empty string clears the field (None)."""
    return {f: (None if arguments[f] == "" else arguments[f]) for f in fields if f in arguments}


def _build(model: type[BaseModel], values: dict[str, Any]) -> Any:
    try:
        return model(**values)
    except ValidationError as exc:
        details = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise _bad_request(details)


def _decimal(arguments: dict[str, Any], key: str, default: str = "0") -> Decimal:
    raw = arguments.get(key)
    try:
        return Decimal(str(raw)) if raw not in (None, "") else Decimal(default)
    except InvalidOperation:
        raise _bad_request(f"{key} must be a number, got {raw!r}")


def _not_found(what: str, entity_id: int) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} {entity_id} not found")


async def handle_finance_planning(command: str, arguments: dict[str, Any], session: AsyncSession) -> Any:
    logger.debug("handle_finance_planning: command=%s args_keys=%s", command, list(arguments.keys()))

    if command == "cash_flow":
        months = require_int(arguments, "months") if arguments.get("months") not in (None, "") else 6
        if not 1 <= months <= 12:
            raise _bad_request("--months must be between 1 and 12")
        return (await PlanningService(session).cash_flow(months)).model_dump(mode="json")

    if command == "emergency_fund":
        return (await PlanningService(session).emergency_fund()).model_dump(mode="json")

    if command == "upcoming":
        months = require_int(arguments, "months") if arguments.get("months") not in (None, "") else 6
        if not 1 <= months <= 12:
            raise _bad_request("--months must be between 1 and 12")
        return (await UpcomingService(session).upcoming(months)).model_dump(mode="json")

    if command == "wishlist_affordability":
        return (await AffordabilityService(session).wishlist()).model_dump(mode="json")

    if command == "projection":
        return await _handle_projection(arguments, ProjectionService(session))

    if command.startswith("loan_"):
        return await _handle_loans(command, arguments, LoanService(session))
    return await _handle_goals(command, arguments, GoalService(session))


async def _handle_projection(arguments: dict[str, Any], service: ProjectionService) -> Any:
    months = require_int(arguments, "months") if arguments.get("months") not in (None, "") else HORIZON_MONTHS
    one_off_in = require_int(arguments, "one_off_in") if arguments.get("one_off_in") not in (None, "") else 1
    prepay_loan = require_int(arguments, "prepay_loan") if arguments.get("prepay_loan") not in (None, "") else None
    one_off, prepay = _decimal(arguments, "one_off"), _decimal(arguments, "prepay")
    if not 12 <= months <= HORIZON_MONTHS:
        raise _bad_request(f"--months must be between 12 and {HORIZON_MONTHS}")
    if not 1 <= one_off_in <= HORIZON_MONTHS:
        raise _bad_request(f"--one-off-in must be between 1 and {HORIZON_MONTHS}")
    if one_off < 0 or prepay < 0:
        raise _bad_request("--one-off and --prepay must not be negative")
    if prepay > 0 and prepay_loan is None:
        raise _bad_request("--prepay needs --prepay-loan (the loan id)")
    result = await service.project(
        _decimal(arguments, "extra_monthly"), one_off, one_off_in, prepay_loan, prepay, months,
        str(arguments.get("series", "")).lower() in ("1", "true", "yes"),
    )
    return result.model_dump(mode="json")


async def _handle_loans(command: str, arguments: dict[str, Any], service: LoanService) -> Any:
    if command == "loan_add":
        loan = await service.create(_build(LoanCreate, _present(arguments, _LOAN_FIELDS)))
        return loan.model_dump(mode="json")

    if command == "loan_list":
        loan_status = arguments.get("status") or None
        if loan_status not in (None, "active", "closed"):
            raise _bad_request("--status must be active or closed")
        return [loan.model_dump(mode="json") for loan in await service.list(loan_status)]

    loan_id = require_int(arguments, "id")
    if command == "loan_update":
        values = _present(arguments, (*_LOAN_FIELDS, "status"))
        if not values:
            raise _bad_request("Nothing to update: pass at least one field")
        loan = await service.update(loan_id, _build(LoanUpdate, values))
        if loan is None:
            raise _not_found("Loan", loan_id)
        return loan.model_dump(mode="json")

    if command == "loan_projection":
        loan = await service.get(loan_id)
        if loan is None:
            raise _not_found("Loan", loan_id)
        result = loan.model_dump(mode="json")
        extra, lump = _decimal(arguments, "extra_monthly"), _decimal(arguments, "lump")
        if extra or lump:
            what_if = await service.what_if(loan_id, extra, lump)
            assert what_if is not None
            result["what_if"] = what_if.model_dump(mode="json")
            if not what_if.fee_known:
                result["what_if"]["note"] = "Early-repayment fee unknown: net saving not computed. Ask the lender."
        return result
    raise _bad_request(f"Unknown finance command: {command}")


async def _handle_goals(command: str, arguments: dict[str, Any], service: GoalService) -> Any:
    if command == "goal_add":
        goal = await service.create(_build(GoalCreate, _present(arguments, _GOAL_FIELDS)))
        return goal.model_dump(mode="json")

    if command == "goal_list":
        goal_status = arguments.get("status") or "active"
        if goal_status not in ("active", "achieved", "archived", "all"):
            raise _bad_request("--status must be active, achieved, archived or all")
        goals = await service.list(None if goal_status == "all" else goal_status)
        return [g.model_dump(mode="json") for g in goals]

    goal_id = require_int(arguments, "id")
    if command == "goal_update":
        values = _present(arguments, (*_GOAL_FIELDS[:1], *_GOAL_FIELDS[2:], "status"))
        if not values:
            raise _bad_request("Nothing to update: pass at least one field")
        goal = await service.update(goal_id, _build(GoalUpdate, values))
        if goal is None:
            raise _not_found("Goal", goal_id)
        return goal.model_dump(mode="json")

    if command == "goal_plan_set":
        values = _present(arguments, ("monthly_contribution", "assumptions"))
        plan = await service.set_plan(goal_id, _build(GoalPlanSet, values))
        if plan is None:
            raise _not_found("Goal", goal_id)
        return plan.model_dump(mode="json")

    if command == "goal_plan_get":
        plans = await service.get_plans(goal_id)
        if plans is None:
            raise _not_found("Goal", goal_id)
        return [p.model_dump(mode="json") for p in plans]
    raise _bad_request(f"Unknown finance command: {command}")
