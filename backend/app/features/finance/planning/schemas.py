from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

Confidence = Literal["low", "ok"]


class MonthFlow(BaseModel):
    period: str
    income: Decimal
    expenses: Decimal
    committed: Decimal
    variable: Decimal
    surplus: Decimal


class UpcomingMonth(BaseModel):
    period: str
    installments: Decimal
    loans: Decimal
    recurring: Decimal
    total: Decimal


class CashFlowResponse(BaseModel):
    currency: str
    months: list[MonthFlow]
    typical_monthly_expenses: Decimal | None
    average_income: Decimal | None
    planning_net_income: Decimal | None
    upcoming_committed: list[UpcomingMonth]
    installment_plans_without_amount: int
    excluded_account_ids: list[int]
    confidence: Confidence
    notes: list[str]


class EmergencyStage(BaseModel):
    months: int
    amount: Decimal
    reached: bool


class EmergencyFundResponse(BaseModel):
    currency: str
    account_ids: list[int]
    balance: Decimal
    typical_monthly_expenses: Decimal | None
    months_of_history: int
    target: Decimal | None
    target_source: Literal["fixed", "months", "unknown"]
    months_covered: Decimal | None
    gap: Decimal | None
    stages: list[EmergencyStage]
    next_stage_months: int | None
    next_stage_amount: Decimal | None
    confidence: Confidence
    notes: list[str]
