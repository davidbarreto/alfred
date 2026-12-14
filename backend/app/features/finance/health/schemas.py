from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["critical", "warning", "info"]
Confidence = Literal["low", "ok"]


class HealthComponent(BaseModel):
    """One part of the score: what was measured, its 0-100 sub-score and the weight it carried."""

    code: str
    label: str
    value: str
    sub_score: int
    weight: int


class HealthWarning(BaseModel):
    code: str
    severity: Severity
    title: str
    evidence: str
    suggestion: str
    goal_id: int | None = None
    loan_id: int | None = None


class HealthTip(BaseModel):
    """An opportunity rather than a risk: a better use of the same money, with the gain when it can be sized."""

    code: str
    title: str
    evidence: str
    suggestion: str
    estimated_gain: Decimal | None = None
    gain_note: str | None = None
    loan_id: int | None = None
    category: str | None = None


class HealthMetrics(BaseModel):
    currency: str = "EUR"
    income_monthly: Decimal | None
    income_source: Literal["planning_net_income", "median", "lower_quartile", "unknown"]
    expenses_typical: Decimal | None
    savings_rate: Decimal | None
    fixed_costs_monthly: Decimal
    debt_payments_monthly: Decimal
    fixed_cost_share: Decimal | None
    debt_share: Decimal | None
    emergency_fund_months: Decimal | None
    emergency_fund_balance: Decimal
    emergency_fund_target: Decimal | None
    net_worth: Decimal | None
    net_worth_change_6m: Decimal | None
    net_worth_change_12m: Decimal | None
    months_with_data: int
    missing_months: int


class HealthResponse(BaseModel):
    period_from: date
    period_to: date
    score: int | None
    confidence: Confidence
    components: list[HealthComponent]
    metrics: HealthMetrics
    warnings: list[HealthWarning]
    tips: list[HealthTip]
    notes: list[str]


class HealthSnapshotCreate(BaseModel):
    notes: str | None = Field(default=None, max_length=2000)


class HealthSnapshotRead(BaseModel):
    id: int
    taken_at: datetime
    period_from: date
    period_to: date
    score: int | None
    confidence: Confidence
    components: list[dict[str, Any]]
    metrics: dict[str, Any]
    warnings: list[dict[str, Any]]
    tips: list[dict[str, Any]]
    notes: str | None

    model_config = {"from_attributes": True}
