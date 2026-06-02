# Task 03 — The budget gate

**Goal:** apply the hard, combined transport + lodging budget gate and produce the deliverable
JSON. This is the step that prevents wasted planning.

## Steps
1. Record the prices you read in stage 2:
   ```
   C:\Python313\python.exe scripts\vacation.py record-prices --search searches\{id}.json --json @prices.json
   ```
   It reports `recorded`, `missing_ids`, and `unknown_ids`. Re-price and re-record any you
   want before gating (optional).
2. Run the gate:
   ```
   C:\Python313\python.exe scripts\vacation.py gate --search searches\{id}.json
   ```
   It writes `searches\{id}.output.json` and prints a compact summary.

## What the gate computes (per candidate)
```
transport_total = rt_per_person * group_size        (×2 first if one-way)
lodging_total   = nightly * trip_nights
subtotal        = transport_total + lodging_total
grand_total     = subtotal + budget_buffer_pct % of total_budget
PASS  if grand_total <= total_budget   else FAIL
```
- The **buffer** reserves money for food/activities/local transport, so a "PASS" is a trip
  the user can actually afford to enjoy, not just arrive at.
- Results are split into:
  - `viable_plans` — PASS, ranked by **value** (lowest budget utilization first).
  - `stretch_plans` — FAIL but within 25 % over budget, each with `minimum_budget_needed`
    and concrete cost-reduction `suggestions`.
- `status` is `viable` (≥1 pass), `stretch_only` (none pass but near-misses exist), or
  `budget_too_low` (returns the cheapest option + the minimum budget it needs). **Never empty.**

## Interpreting the result
- `viable_count >= 3` → great, present the top plans.
- `1–2 viable` → present them plus the stretch options so the user has ≥3 choices.
- `stretch_only` / `budget_too_low` → be honest: the budget doesn't fit the dates/scope.
  Offer the smallest budget bump that unlocks options, or suggest cheaper dates/scope, then
  the user can re-run from stage 1.

Continue to [04-present.md](04-present.md).
