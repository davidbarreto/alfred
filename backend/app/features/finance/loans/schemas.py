from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

LoanStatusValue = Literal["active", "closed"]


class LoanCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    lender: str | None = None
    principal: Decimal = Field(gt=0)
    annual_rate: Decimal = Field(ge=0, le=100)
    apr: Decimal | None = Field(default=None, ge=0, le=100)
    start_date: date
    term_months: int = Field(ge=1, le=600)
    monthly_payment: Decimal = Field(gt=0)
    early_repayment_fee_percent: Decimal | None = Field(default=None, ge=0, le=100)
    notes: str | None = None
    balance_left: Decimal | None = Field(default=None, ge=0)
    balance_as_of: date | None = None
    payment_recurring_id: int | None = None
    payment_category_id: int | None = None
    payment_merchant_pattern: str | None = None

    @model_validator(mode="after")
    def _anchor_is_complete(self) -> "LoanCreate":
        if (self.balance_left is None) != (self.balance_as_of is None):
            raise ValueError("balance_left and balance_as_of go together")
        return self


class LoanUpdate(BaseModel):
    """Partial update; ``exclude_unset`` in callers. The anchor fields may be set to null together."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    lender: str | None = None
    principal: Decimal | None = Field(default=None, gt=0)
    annual_rate: Decimal | None = Field(default=None, ge=0, le=100)
    apr: Decimal | None = Field(default=None, ge=0, le=100)
    start_date: date | None = None
    term_months: int | None = Field(default=None, ge=1, le=600)
    monthly_payment: Decimal | None = Field(default=None, gt=0)
    early_repayment_fee_percent: Decimal | None = Field(default=None, ge=0, le=100)
    status: LoanStatusValue | None = None
    notes: str | None = None
    balance_left: Decimal | None = Field(default=None, ge=0)
    balance_as_of: date | None = None
    payment_recurring_id: int | None = None
    payment_category_id: int | None = None
    payment_merchant_pattern: str | None = None


class LoanRead(BaseModel):
    id: int
    name: str
    lender: str | None
    principal: Decimal
    annual_rate: Decimal
    apr: Decimal | None
    start_date: date
    term_months: int
    monthly_payment: Decimal
    early_repayment_fee_percent: Decimal | None
    status: LoanStatusValue
    notes: str | None
    balance_left: Decimal | None
    balance_as_of: date | None
    payment_recurring_id: int | None
    payment_category_id: int | None
    payment_merchant_pattern: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class LoanProjection(LoanRead):
    """A loan with what is computed from its terms as of a day."""

    as_of: date
    computed_balance_left: Decimal
    principal_repaid: Decimal
    progress_percent: Decimal
    next_payment_date: date | None
    next_payment_interest: Decimal | None
    next_payment_principal: Decimal | None
    payoff_date: date | None
    payments_remaining: int | None
    interest_remaining: Decimal | None
    never_paid_off: bool


class LoanSchedulePoint(BaseModel):
    due: date
    interest: Decimal
    principal: Decimal
    balance_after: Decimal


class LoanSchedule(BaseModel):
    """The installments still to come, for the balance chart; ``balance_now`` is the balance before the first one."""

    loan_id: int
    as_of: date
    extra_monthly: Decimal
    lump: Decimal
    balance_now: Decimal
    never_paid_off: bool
    points: list[LoanSchedulePoint]


class LoanWhatIf(BaseModel):
    loan_id: int
    extra_monthly: Decimal
    lump: Decimal
    months_saved: int
    interest_saved: Decimal
    new_payoff_date: date | None
    fee: Decimal | None
    net_saving: Decimal | None
    fee_known: bool
