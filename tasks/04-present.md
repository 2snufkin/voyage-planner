# Task 04 — Present results + hand off to the itinerary planner

**Goal:** turn `searches\{id}.output.json` into a clear, agency-style comparison the user can
act on — and only THEN build a detailed day-by-day plan for a chosen, already-affordable
destination.

## 1. Render a comparison table
Read the output JSON and present `viable_plans` (and stretch options if fewer than 3 viable)
as a table. Formal but plain language, no jargon. Suggested columns:

| # | Destination | Transport (carrier, RT/pers, times) | Lodging (name, €/night) | Total (group) | Per person | Left for spending | Deals |
|---|---|---|---|---|---|---|---|

End with the one-line `message` from the JSON, and for any stretch option state the
`minimum_budget_needed` and the `suggestions`.

Rules:
- Quote the numbers from the JSON verbatim — do not re-estimate.
- Lead with the best-value (rank 1) but make clear all listed options fit the budget.
- If `status` is `stretch_only` or `budget_too_low`, say so plainly and give the smallest
  budget change that unlocks options. Offer to re-run stage 1 with adjusted inputs.

## 2. Offer the detailed itinerary (only for a viable pick)
Once the user picks a viable destination, hand off to the existing `/vacation-planner`
orchestrator. Build its Phase-1 intake block from the chosen plan + the form:
```
destination       = plan.destination
start_date        = trip.depart_date
end_date          = trip.return_date
group_composition = "{group_adults} adults" (+ children if any)
budget_tier       = from utilization_pct:  <=50 premium | 51-70 mid | 71-85 mid | >85 shoestring
interests         = the form's vibe_filter (or "general sightseeing + food")
```
Tell `/vacation-planner` the transport and lodging are already chosen (pass the carrier,
times, hotel name and nightly rate as anchors) so it plans days, food, and events around a
budget that already works — **the lodging cost can never blow up the plan after the fact.**

## 3. Close the loop
- The canonical artifact is `searches\{id}.output.json` (re-readable, feeds the planner).
- Remind the user prices were live at read time and to re-verify before booking — this tool
  recommends, it does not book.
