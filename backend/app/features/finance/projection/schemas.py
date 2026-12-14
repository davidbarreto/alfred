from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class ProjectionMilestone(BaseModel):
    """When one target is reached in each scenario (`YYYY-MM`), or None when it is not within the horizon."""

    code: str
    label: str
    goal_id: int | None = None
    loan_id: int | None = None
    target_date: date | None = None
    already_reached: bool = False
    plan: str | None = None
    current: str | None = None
    cautious: str | None = None
    needed_monthly: Decimal | None = None
    note: str | None = None


class ProjectionPoint(BaseModel):
    month: str
    buffer: Decimal
    loans: Decimal


class ProjectionResponse(BaseModel):
    as_of: date
    horizon_months: int
    assumptions: dict[str, Any]
    milestones: list[ProjectionMilestone]
    series: list[ProjectionPoint] = Field(default_factory=list)
    notes: list[str]
