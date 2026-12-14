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

`finance.*` on `/settings#finance`, group Planning: `planning_net_income` (the conservative monthly take-home; extra-pay months are lumps and never part of it), `emergency_fund_months` (default 6, 1-12), `emergency_fund_target` (a fixed amount that replaces months), `emergency_fund_account_ids` and `planning_excluded_account_ids` (comma-separated account ids). Unset account ids mean: active savings and cash accounts count as the fund; nothing is ignored.

## Emergency fund

`GET /finance/planning/emergency-fund`, command `emergency_fund`. **Counted balance**: the `Account.balance` of the fund accounts, EUR only (checking never counts unless configured). **Typical monthly expenses**: the median of the last 12 *complete* monthly expense totals, with transfers confirmed against another account, trip spend (tag `travel`) and the ignored accounts left out. **Stages**: 1 month, 3 months, then the configured months; the target is the fixed override or typical × months. `next_stage_*` is the first stage not yet reached. Fewer than 3 months of data (or none) is `confidence: low` with a note.

## Cash flow

`GET /finance/planning/cash-flow?months=6` (1-12), command `cash_flow`. Per complete month: income, expenses, **committed** (transactions linked to an installment plan, or matching an active recurring expense rule's merchant, or a loan's payment link), **variable** (the rest) and surplus. Plus the next 6 months of committed outgoings: open installment plans (an even split of the original amount over the installments left; plans with no known amount are counted and noted), active loans' payments and the monthly equivalent of active recurring expense rules (a loan's own rule is not counted twice). EUR only; the ignored accounts are skipped everywhere.

## MCP commands (`alfred_finance`, not in the Telegram menu)

`cash_flow`, `emergency_fund`, `loan_add`, `loan_list`, `loan_update`, `loan_projection`, `goal_add`, `goal_list`, `goal_update`, `goal_plan_set`, `goal_plan_get` (`handlers/finance_planning.py`), next to the read-only trend commands (`handlers/finance_trends.py`: `net_worth`, `spending_over_time`, `income_vs_expense`, `spending_by_account`, `income_report`, `coverage`, `budget_history`, `budget_averages`, `installments`). An empty value clears a field on update. Restart the MCP container after deploying: its catalog is fetched once.

## Portal

Routes in `web/app/routes/finance_planning.py`. The finance page has a **Goals** card (first 5 goals, "See all N" to `/finance/goals`) and links to `/finance/loans`.

- `/finance/goals` lists every goal (`?status=all` adds achieved and archived) with a **New goal** dialog; each name opens `/finance/goals/{id}`: progress, details, the active plan and the 5 latest plans (a "See all N" link to `/finance/goals/{id}/plans` when there are more), an **Edit** dialog (name, target, date, account or loan, priority, status, notes; the kind is fixed after creation) and a **Set plan / New plan** dialog (a new plan becomes the active one, the old stays in the history).
- `/finance/loans` lists the loans (`?status=closed`) with a **New loan** dialog; each name opens `/finance/loans/{id}`: the figures, a line chart of the balance after each installment still to come (`GET /finance/loans/{id}/schedule`), a **What if I pay more?** box (extra every month and/or a lump: months and interest saved, the fee and net saving, or "fee unknown"; the new balance line is drawn next to the current one) and an **Edit** dialog (terms, the statement anchor, the payment link by category or merchant text, status). `payment_recurring_id` is not on the form: ask Claude to link a recurring rule.
- **Forms** (`static/js/finance-planning.js`): `<form data-plan-form data-method data-mode>` sends its named fields as JSON to a thin portal route that forwards to the backend, then reloads (a created goal or loan opens its own page). An empty field is left out when creating and sent as null when editing, which clears it. The statement balance and its date must be filled together.
- `GET /finance/loans/{id}/schedule?extra_monthly=&lump=` returns the installments still to come (interest, principal, balance after each), with the same scenario as the what-if; empty with `never_paid_off` when the payment does not cover the interest.
- Numbers link to their source: the goal's account or loan, the loan's payment transactions.

Data can still be entered through Claude and the commands; the forms and the commands write the same tables.

## Privacy

The skill text is public and carries no personal data; a guard test (`tests/test_advisor_skill_privacy.py`) fails on an IBAN, a card or account number, an email, a currency amount or a dated figure in `.claude/skills/alfred-financial-advisor/`. Fixtures and Postman use invented loans and amounts.
