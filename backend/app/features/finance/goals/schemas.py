from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

GoalKind = Literal["buffer", "pay_off", "save"]
GoalStatus = Literal["active", "achieved", "archived"]


class GoalCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    kind: GoalKind
    target_amount: Decimal | None = Field(default=None, gt=0)
    target_date: date | None = None
    account_id: int | None = None
    loan_id: int | None = None
    priority: int = Field(default=100, ge=1, le=1000)
    notes: str | None = None

    @model_validator(mode="after")
    def _kind_has_what_it_needs(self) -> "GoalCreate":
        if self.kind == "pay_off" and self.loan_id is None:
            raise ValueError("a pay_off goal needs loan_id")
        if self.kind == "save" and (self.account_id is None or self.target_amount is None):
            raise ValueError("a save goal needs account_id and target_amount")
        return self


class GoalUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    target_amount: Decimal | None = Field(default=None, gt=0)
    target_date: date | None = None
    account_id: int | None = None
    loan_id: int | None = None
    priority: int | None = Field(default=None, ge=1, le=1000)
    status: GoalStatus | None = None
    notes: str | None = None


class GoalPlanSet(BaseModel):
    monthly_contribution: Decimal = Field(ge=0)
    assumptions: str | None = None


class GoalPlanRead(BaseModel):
    id: int
    goal_id: int
    monthly_contribution: Decimal
    assumptions: str | None
    active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class GoalRead(BaseModel):
    id: int
    name: str
    kind: GoalKind
    target_amount: Decimal | None
    target_date: date | None
    account_id: int | None
    loan_id: int | None
    priority: int
    status: GoalStatus
    notes: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class GoalProgress(GoalRead):
    """A goal with derived progress; nothing here is stored."""

    current_amount: Decimal
    target: Decimal | None
    progress_percent: Decimal | None
    gap: Decimal | None
    months_covered: Decimal | None = None
    next_stage_months: int | None = None
    next_stage_amount: Decimal | None = None
    plan: GoalPlanRead | None
    projected_date: date | None
    on_track: bool | None
    """None when there is no plan, no target date or no projection to compare."""
    loan_balance_left: Decimal | None = None
    detail_links: dict[str, str] = Field(default_factory=dict)
