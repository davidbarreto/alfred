from pydantic import BaseModel

from app.features.core.settings.metadata import setting

# The constants the import used before they became finance.* settings.
DEFAULT_IMPORT_KNN_LIMIT = 7
DEFAULT_IMPORT_KNN_THRESHOLD = 0.72
DEFAULT_IMPORT_KNN_MIN_VOTE = 0.7
DEFAULT_IMPORT_NEAR_DUPLICATE_DAYS = 7
DEFAULT_EMERGENCY_FUND_MONTHS = 6
DEFAULT_INFLATION_RATE = 2.0
DEFAULT_INCOME_GROWTH_RATE = 0.0


class FinanceSettingsRead(BaseModel):
    cycle_start_day: int
    import_knn_limit: int = DEFAULT_IMPORT_KNN_LIMIT
    import_knn_threshold: float = DEFAULT_IMPORT_KNN_THRESHOLD
    import_knn_min_vote: float = DEFAULT_IMPORT_KNN_MIN_VOTE
    import_near_duplicate_days: int = DEFAULT_IMPORT_NEAR_DUPLICATE_DAYS
    planning_net_income: float | None = None
    emergency_fund_months: int = DEFAULT_EMERGENCY_FUND_MONTHS
    inflation_rate: float = DEFAULT_INFLATION_RATE
    income_growth_rate: float = DEFAULT_INCOME_GROWTH_RATE
    emergency_fund_target: float | None = None
    emergency_fund_account_ids: str = ""
    planning_excluded_account_ids: str = ""


class FinanceSettingsUpdate(BaseModel):
    """Partial update: a field left out, or null, is untouched."""

    cycle_start_day: int | None = setting(
        "Cycle start day",
        "The day of the month your finance cycle starts (e.g. payday). Budgets and monthly totals count from it.",
        unit="day of month",
        ge=1,
        le=28,
    )
    import_knn_limit: int | None = setting(
        "Similar past transactions", "How many past transactions vote on an imported row's category.",
        unit="transactions", group="Statement import matching", advanced=True, ge=1, le=50,
    )
    import_knn_threshold: float | None = setting(
        "Similar from", "Similarity a past transaction needs to vote.",
        group="Statement import matching", advanced=True, step=0.01, ge=0, le=1,
    )
    import_knn_min_vote: float | None = setting(
        "Suggest a category from", "Share of the votes a category needs to be suggested.",
        group="Statement import matching", advanced=True, step=0.01, ge=0, le=1,
    )
    import_near_duplicate_days: int | None = setting(
        "Possible duplicate window",
        "An imported row gets a \"possible duplicate\" warning when the account already has a transaction of the same "
        "amount within this many days.",
        unit="days", group="Statement import matching", advanced=True, ge=1, le=60,
    )
    planning_net_income: float | None = setting(
        "Monthly net income for planning",
        "The conservative monthly take-home the financial advisor plans on. Extra-pay months (13th/14th pay, overtime) "
        "are not included: they are treated as lump sums.",
        unit="EUR / month", group="Planning", ge=0,
    )
    emergency_fund_months: int | None = setting(
        "Emergency fund, months of expenses",
        "The final target of the emergency fund, in months of typical expenses. The advisor works up to it in stages "
        "(1 month, 3 months, then this).",
        unit="months", group="Planning", ge=1, le=12,
    )
    inflation_rate: float | None = setting(
        "Expected inflation",
        "Yearly price growth the projections apply to everyday spending and recurring bills. Look up the current rate "
        "and update it now and then.",
        unit="% / year", group="Planning", step=0.1, ge=0, le=20,
    )
    income_growth_rate: float | None = setting(
        "Expected income growth",
        "Yearly growth of take-home income in projections. 0 is the cautious choice: when prices rise and pay does not, "
        "the surplus shrinks.",
        unit="% / year", group="Planning", step=0.1, ge=0, le=20,
    )
    emergency_fund_target: float | None = setting(
        "Emergency fund, fixed target",
        "A fixed amount that replaces months of expenses as the target. Leave empty to use months.",
        unit="EUR", group="Planning", ge=0,
    )
    emergency_fund_account_ids: str | None = setting(
        "Emergency fund accounts",
        "Account ids (comma-separated) whose balance counts as the emergency fund. Empty: every active savings and cash account.",
        widget="text", group="Planning", max_length=200,
    )
    planning_excluded_account_ids: str | None = setting(
        "Accounts the advisor ignores",
        "Account ids (comma-separated) left out of the financial advisor's numbers, for example an account whose "
        "balance is not trustworthy yet.",
        widget="text", group="Planning", max_length=200,
    )
