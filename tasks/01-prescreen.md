# Task 01 — Pre-screen candidates

**Goal:** turn the form into ~8 candidate destinations worth live-pricing, without touching
a browser. This is the cheap pre-gate that keeps the expensive Playwright work small.

## Steps
1. Ensure the form exists at `data\search.local.json` (copy from `data\search.example.json`
   and edit). Validate the values with the user if anything looks off.
2. Run:
   ```
   C:\Python313\python.exe scripts\vacation.py prescreen --form data\search.local.json
   ```
3. The command prints JSON: `search_id`, `state_file`, and up to 8 `candidates`, each with
   `id`, `city`, `transport_mode` (`train` = domestic via SNCF/OUIGO, `flight` = international
   via Google Flights), and `probe_urls` (the exact pages to open in stage 2).

## What the pre-gate does (so you can explain it)
- Filters by `tourism_scope` (domestic / international / both), optional `region_filter`,
  `vibe_filter`, and `max_transport_hours`.
- Ranks by a rough from-Paris cost prior (`cost_index`) and keeps only destinations whose
  estimated trip cost is within 120 % of the budget — then takes the 8 best-value.
- **This prior is only a filter.** The real money decision happens in stage 3 on live prices.

## On error
- `{"error": "no candidate destinations matched ..."}` → tell the user and suggest: raise
  `total_budget`, relax `vibe_filter`/`region_filter`, or widen `tourism_scope`. Do not invent
  destinations.
- Any validation error (bad date, inverted dates, budget ≤ 0) → fix the form and re-run.

Record the `search_id` / `state_file`; stage 2 and 3 need it.
