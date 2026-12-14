# Finance goals, loans and planning (financial advisor v0)

The facts behind the `alfred-financial-advisor` skill ([advisors.md](../advisors.md)): loans, goals and plans, the emergency fund and cash flow. Alfred stores and computes; the skill (Claude web) reads, proposes and writes after the user agrees. Code: `features/finance/{loans,goals,planning}/`.

## Loans

`finance.loans` holds a loan's **terms** (migration 108): name, lender, principal, annual rate (%), optional APR, start date, term in months, monthly payment, optional early-repayment fee (% of the amount prepaid; null = unknown), status `active` / `closed`, notes. Balance left, the interest and principal split, the payoff date and the interest remaining are **computed, never stored** (`loans/amortization.py`, pure functions):

- Payment `k` falls due `k` months after the start date (day clamped to the month's end); interest accrues monthly at `annual_rate / 12`; the last payment is the remainder.
- **Statement anchor**: `balance_left` + `balance_as_of` (both or neither). The schedule then restarts from that balance on that date, so the computed figures match the lender's statement; update it with every new statement.
- A payment that does not cover the interest sets `never_paid_off` (no payoff date, no interest remaining) instead of looping.
- **Payment link** (how committed spending recognises the payments): `payment_recurring_id`, `payment_category_id` or `payment_merchant_pattern` (text in the merchant or description).
- **What-if** (`GET /finance/loans/{id}/what-if?extra_monthly=&lump=`, the `loan_projection` command with `--extra` / `--lump`): months and interest saved, the new payoff date and the fee on the lump. With the fee unknown, `net_saving` is `null` and `fee_known` false: the advisor says "fee unknown", never a guess. Prepayments are not recorded in v0, only simulated.
- `interest_rate` (nullable) on `finance.accounts` (the rate when a credit account is not paid in full) and `finance.installment_plans`; stored only, no calculation uses them yet.

## Goals and plans

`finance.goals`: `kind` `buffer` (the emergency fund; balance read from the planning accounts), `pay_off` (needs `loan_id`; progress is principal repaid) or `save` (needs `account_id` and `target_amount`; progress is that account's balance). Also `target_date`, `priority` (lower first), `status` `active` / `achieved` / `archived`, notes. Tracking is by balance only: no earmarks, contributions log or safe-to-spend in v0.

`finance.goal_plans`: the monthly contribution (an extra payment for `pay_off`) and an assumptions text. One plan is active per goal (partial unique index); setting a new one deactivates the old, which stays as history (`GET /finance/goals/{id}/plans`, active first).

Progress is **derived** (`GoalProgress`): current amount, target, percent, gap, the projected date (gap divided by the plan's monthly amount; for `pay_off` the loan what-if with the plan as extra payment) and `on_track` (projected date on or before the target date; null without a plan or a target date). A buffer goal also carries months covered and the next stage.

## Planning settings

`finance.*` on `/settings#finance`, group Planning: `planning_net_income` (the conservative monthly take-home; extra-pay months are lumps and never part of it), `emergency_fund_months` (default 6, 1-12), `emergency_fund_target` (a fixed amount that replaces months), `inflation_rate` (default 2% a year) and `income_growth_rate` (default 0%) for the projection, `emergency_fund_account_ids` and `planning_excluded_account_ids` (comma-separated account ids). Unset account ids mean: active savings and cash accounts count as the fund; nothing is ignored.

## Emergency fund

`GET /finance/planning/emergency-fund`, command `emergency_fund`. **Counted balance**: the `Account.balance` of the fund accounts, EUR only (checking never counts unless configured). **Typical monthly expenses**: the median of the last 12 *complete* monthly expense totals, with transfers confirmed against another account, trip spend (tag `travel`) and the ignored accounts left out. **Stages**: 1 month, 3 months, then the configured months; the target is the fixed override or typical × months. `next_stage_*` is the first stage not yet reached. Fewer than 3 months of data (or none) is `confidence: low` with a note.

## Cash flow

`GET /finance/planning/cash-flow?months=6` (1-12), command `cash_flow`. Per complete month: income, expenses, **committed** (transactions linked to an installment plan, or matching an active recurring expense rule's merchant, or a loan's payment link), **variable** (the rest) and surplus. Plus the next 6 months of committed outgoings: open installment plans (an even split of the original amount over the installments left; plans with no known amount are counted and noted), active loans' payments and the monthly equivalent of active recurring expense rules (a loan's own rule is not counted twice). EUR only; the ignored accounts are skipped everywhere.

## Checkup: health score, warnings and tips

`GET /finance/health` and the `health` command compute a checkup **now** from cash flow, the emergency fund, budgets, goals, loans and net worth (`features/finance/health/`). The rules are pure functions in `scoring.py` (every threshold in one place, pinned by tests); `service.py` only gathers the inputs. Nothing is stored until `POST /finance/health/snapshots` (`health_snapshot`, with optional `notes`: what was suggested) writes a row to `finance.health_snapshots` (migration 113); `GET /finance/health/snapshots` (`health_history`) reads them newest first, so the next session can say what changed.

- **Income** for every ratio: the `planning_net_income` setting when set; else the median of the last 6 complete months, or their lower quartile when the months differ by more than 30% (irregular income plans on the low end). The response says which (`income_source`).
- **Score** (0-100, six parts): savings rate 25, emergency buffer 20, budget adherence 15, fixed-cost load 15, net worth trend 15, goal pace 10. Each part maps to a sub-score by piecewise-linear points (`SAVINGS_RATE_POINTS`, `FIXED_COST_POINTS`, `TREND_POINTS`); a part with no data (no budgets, no goal with a target date, under a year of net worth) is skipped and the rest re-weighted. `confidence` is `low` with under 3 months of expenses, 2+ months without imports in the last 6, or no income.
- **Warnings** (`critical` / `warning` / `info`, each with evidence and a suggestion): `no_emergency_fund` (under 1 month), `low_emergency_fund` (under 3 months or half the target), `goal_before_buffer`, `goal_off_pace` (needs over 1.5x the plan), `goals_overcommitted`, `spending_exceeds_income` (2 of the last 3 months), `negative_trend`, `lifestyle_creep` (spend growth 10 points above income growth), `high_fixed_costs` (over 50%, critical over 65%), `debt_load` (over 20%, critical over 35%), `budget_always_blown` (3 complete cycles), `upcoming_not_covered`, `low_confidence`. Fixed costs are next month's recurring bills, installments and loan payments; debt is installments and loans.
- **Tips** (opportunities, with an `estimated_gain` when it can be sized): `prepay_debt` (a loan at 4% or more, buffer at target, no critical `no_emergency_fund` / `spending_exceeds_income`; interest and months saved by putting the typical surplus, in tens, on it; the fee is "unknown" until set), `move_idle_cash` (checking above 2 months of expenses while the buffer is short) and `budget_reset` (a category under 70% of its target for 3 cycles). A tip that breaks the advisor's order (prepaying with no buffer) is not offered.
- **Not built yet** (the plan lists them; they need data Alfred does not hold): earmark and safe-to-spend warnings, card interest, subscription creep and unused subscriptions, `installments_stacking`, and the uncategorised-share part of `low_confidence`.

## Projection: when will I get there?

`GET /finance/projection` and the `projection` command run a month-by-month simulation (`features/finance/projection/`: `simulation.py` is pure, `service.py` gathers the inputs) for up to 10 years and report the month (`YYYY-MM`) each milestone is reached: the emergency fund at 1 month and at its target, each active loan paid off, debt free, and each savings goal. Every milestone has three dates, a range and never one date alone; `null` means not reached within the horizon.

- **Scenarios**: `plan` (each goal's planned monthly amount, in priority order, capped by the surplus), `current` (no plans: the whole surplus goes down the ladder, buffer to 1 month, buffer to target, loans at 4% or more by rate, then savings goals by priority) and `cautious` (plan mode with the lower-quartile income, the upper-quartile variable spend and inflation 1.5 points higher).
- **Inputs**: income baseline as in the checkup, the median variable spend of the last 6 complete months, recurring bills and installments as scheduled (installments end), loan payments from each loan's own balance and rate, and two settings, `inflation_rate` (default 2% a year, applied to variable spend and recurring bills) and `income_growth_rate` (default 0%, the cautious choice). A deficit month draws the buffer down. Savings interest and investment returns are not modelled.
- **What-ifs** (query parameters / command flags): `extra_monthly` (negative = more spending), `one_off_amount` with `one_off_in_months` (a purchase), `prepay_loan_id` with `prepay_amount` (a lump on a loan, spent from cash in month 1), `months` (12-120) and `series` (the plan scenario's monthly buffer and loan balance, for a chart).
- A savings goal whose plan misses its target date carries `needed_monthly`, the amount that would reach it. A loan whose payment never covers its interest is left out with a note. Fewer than 3 complete months adds a "rough guess" note.
- **Not built yet**: storing the projected months on snapshots to compare predictions with what happened, per-recurring price increases, personal inflation per category, special-regime income changes and goal targets indexed to inflation.

## Upcoming spending and the wishlist (phase 5)

`features/finance/upcoming/` and `features/finance/affordability/`. Both feed the advisor with things other Alfred modules already know.

- **Upcoming** (`GET /finance/planning/upcoming?months=6`, command `upcoming`, 1-12 months): planned **trips** starting in the window and **birthdays** of contacts (not the user's own). A trip is priced at the *median daily cost of past trips* (their `overall` spend by the trip Cost card's rule, trips with no spend ignored) times its days, minus what is already charged to it; never below zero. With no past trip spend the trip is *unpriced* (`amount` null) and a note says so; under 3 past trips the note says the estimate is rough. Birthdays are listed unpriced (Alfred stores no gift budget). Each item carries its `basis`; `monthly_totals` and `priced_total` cover priced items only. Trips already underway are not listed (their spend is in the cash flow).
- **Warning `upcoming_not_covered`** (checkup): the priced upcoming total of the next 3 months exceeds three months of the median surplus (a negative surplus covers nothing). Severity `warning`. The plan's "plus goal savings" is left out: plan contributions are paid from that same surplus, so adding them would count it twice.
- **Wishlist affordability** (`GET /finance/planning/wishlist-affordability`, command `wishlist_affordability`): for each wishlist item (first 50) with a price, the plan scenario is run with the price spent today and compared with the base run (`ProjectionService.compare_purchases`). Verdict `fits` (no milestone moves), `delays` (each moved milestone with `months_later`, or null when it falls out of the 10-year horizon, plus the month it had and now has), `unpriced` or `unknown` (not enough history). Items are judged alone, not as a basket; sorted fits first, then by price.
- **Tasks and memories** need no backend: the skill creates tasks with `alfred_task add` for plan actions and saves stated constraints with `alfred_memory add` (topic `finance`). Plan levers as rows (`goal_plan_levers`) were not built; the skill writes the lever as the plan's `assumptions` text and as a task.
- **Not built**: yearly events from the calendar (December, annual bills) as upcoming items, per-trip budgets stored on the trip, shopping-list grocery estimates (products carry no prices) and a "money admin" slot in the week plan.

## MCP commands (`alfred_finance`, not in the Telegram menu)

`cash_flow`, `emergency_fund`, `loan_add`, `loan_list`, `loan_update`, `loan_projection`, `goal_add`, `goal_list`, `goal_update`, `goal_plan_set`, `goal_plan_get` (`handlers/finance_planning.py`), `projection` (`handlers/finance_planning.py`), `upcoming` and `wishlist_affordability` (`handlers/finance_planning.py`), `health`, `health_snapshot`, `health_history` (`handlers/finance_health.py`), next to the read-only trend commands (`handlers/finance_trends.py`: `net_worth`, `spending_over_time`, `income_vs_expense`, `spending_by_account`, `income_report`, `coverage`, `budget_history`, `budget_averages`, `installments`). An empty value clears a field on update. Restart the MCP container after deploying: its catalog is fetched once.

## Portal

Routes in `web/app/routes/finance_planning.py` and `finance_health.py`. The finance page opens with a red banner for up to 3 `critical` warnings and a **Financial health** card (score, confidence, warning and tip counts), both linking to `/finance/health`: the score parts as bars, every warning and tip (linking to their goal or loan), the notes about the numbers, a **Save this checkup** form (optional note) and the 5 latest saved checkups with a "See all" link to `/finance/health/history`. It also has a **Goals** card (first 5 goals, "See all N" to `/finance/goals`) and links to `/finance/loans`.

- `/finance/goals` lists every goal (`?status=all` adds achieved and archived) with a **New goal** dialog; each name opens `/finance/goals/{id}`: progress, details, the active plan and the 5 latest plans (a "See all N" link to `/finance/goals/{id}/plans` when there are more), an **Edit** dialog (name, target, date, account or loan, priority, status, notes; the kind is fixed after creation) and a **Set plan / New plan** dialog (a new plan becomes the active one, the old stays in the history).
- `/finance/loans` lists the loans (`?status=closed`) with a **New loan** dialog; each name opens `/finance/loans/{id}`: the figures, a line chart of the balance after each installment still to come (`GET /finance/loans/{id}/schedule`), a **What if I pay more?** box (extra every month and/or a lump: months and interest saved, the fee and net saving, or "fee unknown"; the new balance line is drawn next to the current one) and an **Edit** dialog (terms, the statement anchor, the payment link by category or merchant text, status). `payment_recurring_id` is not on the form: ask Claude to link a recurring rule.
- **Forms** (`static/js/finance-planning.js`): `<form data-plan-form data-method data-mode>` sends its named fields as JSON to a thin portal route that forwards to the backend, then reloads (a created goal or loan opens its own page). An empty field is left out when creating and sent as null when editing, which clears it. The statement balance and its date must be filled together.
- `GET /finance/loans/{id}/schedule?extra_monthly=&lump=` returns the installments still to come (interest, principal, balance after each), with the same scenario as the what-if; empty with `never_paid_off` when the payment does not cover the interest.
- Numbers link to their source: the goal's account or loan, the loan's payment transactions.

Data can still be entered through Claude and the commands; the forms and the commands write the same tables.

## Privacy

The skill text is public and carries no personal data; a guard test (`tests/test_advisor_skill_privacy.py`) fails on an IBAN, a card or account number, an email, a currency amount or a dated figure in `.claude/skills/alfred-financial-advisor/`. Fixtures and Postman use invented loans and amounts.
