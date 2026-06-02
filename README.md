# vacation-finder

A reusable, **budget-first** trip finder. You give it a budget, dates, and an origin (default
**Paris**); it proposes destinations and checks **transport + lodging cost together against
your budget *before* any itinerary is planned** — so you never again plan a whole trip only to
have the hotel price kill it at the end.

> **The problem it fixes:** find a cheap flight → plan everything → discover hotels are
> €250/night → give up, all the work wasted. Here, lodging is priced *with* transport up
> front, and only destinations that pass the budget gate ever reach detailed planning.

## How it's built (Javello-style)
Same pattern as the sibling `Javello` project — **Playwright MCP + JSON data + task
runbooks**, with the host LLM (Claude) as the engine — plus one small, dependency-free Python
script for the deterministic budget math.

```
.mcp.json            registers the Playwright MCP server (the "eyes")
data/
  search.schema.json / search.example.json   the reusable input form
  destinations.json (+ schema)                116 destinations: 30 French rail + 86 intl
tasks/00..04.md      the runbook the host follows (conductor instructions)
scripts/vacation.py  the "brain": prescreen / record-prices / gate  (stdlib only)
scripts/tests/       pytest unit tests for the budget gate + pre-screen
searches/            runtime: {id}.json (interchange) and {id}.output.json (deliverable)
```

- **Brain** (`scripts/vacation.py`): destination pre-screening + the budget gate + state.
  No network, no scraping — fully deterministic and unit-tested.
- **Eyes** (Playwright MCP): the host drives a real browser to read live prices from
  **OUIGO / SNCF Connect** (domestic trains), **Google Flights** (international), and
  **Booking.com** (lodging). Reading the rendered page is more accurate than any scraper and
  needs no API keys (Amadeus shut down personal access).
- **Conductor** (the host LLM): runs the four stages, gluing brain and eyes together.

## Requirements
- Python at `C:\Python313\python.exe` (3.13). The script is **stdlib only — nothing to install.**
- Node + `npx` (for `@playwright/mcp`, already used by Javello).
- Pricing runs inside an MCP host (Claude Code / Desktop) with Playwright MCP connected.

## Usage
1. Copy the form and edit it (budget is the primary constraint):
   ```
   copy data\search.example.json data\search.local.json
   ```
   Key fields: `total_budget`, `depart_date`, `trip_nights`, `tourism_scope`
   (`domestic` = France by train, `international` = abroad by flight, `both` = merged &
   ranked by value), `group_adults` (default 2), optional `vibe_filter` / `region_filter` /
   `max_transport_hours`, and `budget_buffer_pct` (money held back for food/activities).
2. In the MCP host, follow [tasks/00-run.md](tasks/00-run.md). In short:
   ```
   C:\Python313\python.exe scripts\vacation.py prescreen --form data\search.local.json
   #   → host reads live prices via Playwright (tasks/02-price.md) into prices.json
   C:\Python313\python.exe scripts\vacation.py record-prices --search searches\{id}.json --json @prices.json
   C:\Python313\python.exe scripts\vacation.py gate --search searches\{id}.json
   ```
3. Read `searches\{id}.output.json`: `viable_plans` (ranked by value) + `stretch_plans`
   (near-misses with the minimum budget they need). Pick one and hand it to
   `/vacation-planner` for the day-by-day itinerary.

## Output (`searches/{id}.output.json`)
`status` is one of `viable` / `stretch_only` / `budget_too_low` (never empty). Each viable
plan carries the carrier + times, hotel + nightly rate, a full cost breakdown
(`grand_total`, `per_person`, `remaining`, `utilization_pct`), deals, and source URLs.

## Token efficiency
A naive version (dump every browser snapshot into context, price all ~116 destinations) would
cost roughly **120–180k tokens/run**. This design targets **~20–30k** by:
1. **Pre-gating ~116 → 8** candidates before any browsing (≈16 page reads, not hundreds).
2. **Extracting only the price/times** from each page — never pasting full snapshots into
   context (they stay in `screenshots/` for audit). *Biggest lever.*
3. **JSON files as the interchange** — stages pass file paths + compact summaries, not data.
4. **Deterministic math in Python** — zero tokens on arithmetic, no correction loops.
5. **Resumable state** — re-runs reuse cached prices.

## Tests
```
C:\Python313\python.exe -m pytest scripts\tests\ -q
```

## Caveats
- Prices are live at read time; **re-verify before booking.** This tool recommends, it does
  not book. You are responsible for reservations, visas, and travel insurance.
- `cost_index` in the dataset is a rough from-Paris prior used **only** for pre-screening; the
  budget gate always decides on live prices.
