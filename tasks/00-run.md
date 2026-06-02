# Task 00 — Run a vacation search (master runbook)

You are the **conductor**. The `vacation-finder` brain is `scripts/vacation.py` (deterministic
logic + state); the **eyes** are the **Playwright MCP** server (live price reads). You glue
them together. The golden rule:

> **Validate transport + lodging against the budget TOGETHER, up front. Never plan a day
> for a destination that has not passed the budget gate.**

Run the four stages in order. Each stage reads/writes JSON files so you carry only compact
summaries in context (see token notes in the README).

| Stage | File | What you do |
|---|---|---|
| 1 | [01-prescreen.md](01-prescreen.md) | validate the form → ~8 candidate destinations |
| 2 | [02-price.md](02-price.md) | drive Playwright to read live transport + lodging prices |
| 3 | [03-gate.md](03-gate.md) | run the budget gate → `{id}.output.json` |
| 4 | [04-present.md](04-present.md) | render the itinerary table + hand off to `/vacation-planner` |

## Quick path
```
C:\Python313\python.exe scripts\vacation.py prescreen --form data\search.local.json
# → drive Playwright per candidate (task 02), collect prices into a list
C:\Python313\python.exe scripts\vacation.py record-prices --search searches\{id}.json --json @prices.json
C:\Python313\python.exe scripts\vacation.py gate --search searches\{id}.json
# → present searches\{id}.output.json (task 04)
```

## Before you start
- If `data\search.local.json` does not exist, copy `data\search.example.json` to it and
  confirm the values with the user (especially `total_budget`, `depart_date`, `trip_nights`,
  `tourism_scope`). `total_budget` is the primary constraint.
- Confirm Playwright MCP is connected (`/mcp`). If not, prices cannot be read.
- Use `C:\Python313\python.exe` explicitly (the project is stdlib-only — no install needed).
