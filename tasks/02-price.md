# Task 02 — Read live prices with Playwright (the accurate part)

**Goal:** for each candidate from stage 1, read the **real** cheapest round-trip transport
fare and the **real** lowest nightly lodging rate, plus times/carrier and any visible deals.

> **Token discipline (important):** do NOT dump full `browser_snapshot` accessibility trees
> into the conversation. Navigate, then extract ONLY the few values you need (cheapest price,
> times, carrier, hotel name + nightly rate). Full snapshots still land in the Playwright
> `--output-dir` (`screenshots/`) for audit — leave them there. This is the single biggest
> cost lever in the whole tool.

## For each candidate
Use `candidate.probe_urls`. The transport site depends on `transport_mode`:

### Domestic (`transport_mode: "train"`) — SNCF Connect + OUIGO
1. Open **OUIGO** (`https://www.ouigo.com/`): set From = the form's `origin_rail` (Paris),
   To = the candidate city, the outbound `depart_date` and return `return_date`,
   passengers = `group_adults` (+ children). Read the cheapest round-trip total per person
   and the train times/numbers.
2. Open **SNCF Connect** (`https://www.sncf-connect.com/`) and do the same — it covers TGV
   INOUI / Intercités when OUIGO has no seats or is dearer. Keep whichever is cheaper.
3. Note the carrier (OUIGO / TGV INOUI / Intercités), outbound + inbound times and train refs.

### International (`transport_mode: "flight"`) — Google Flights
1. Open the candidate's `probe_urls.transport` (Google Flights deep link from Paris).
2. Read the cheapest round-trip total per person, the airline(s), and rough departure/return
   times. If `origin_airports` has several (CDG/ORY/BVA), prefer the cheapest.

### Lodging (both) — Booking.com
1. Open `probe_urls.lodging` (already carries the dates + party size, sorted by price).
2. Read the **lowest** nightly rate that matches `lodging_style`
   (shoestring→cheapest decent, mid→3★, premium→4★+), the property name, stars, and area.
3. Capture any deal text shown (free cancellation, breakfast included, % off).

## Build the prices list
Collect one record per candidate into `prices.json` (a JSON array). Shape:
```json
[
  {
    "id": "LYON",
    "transport": {
      "mode": "train", "carrier": "OUIGO",
      "rt_per_person": 38.0, "is_round_trip": true,
      "outbound": {"depart": "08:12", "arrive": "10:08", "ref": "OUIGO 7611"},
      "inbound":  {"depart": "18:40", "arrive": "20:36", "ref": "OUIGO 7642"}
    },
    "lodging": {"name": "Hotel X", "nightly": 98.0, "stars": 3, "area": "Presqu'ile"},
    "deals": ["OUIGO promo fare", "free cancellation"],
    "source_urls": ["https://www.ouigo.com/...", "https://www.booking.com/..."]
  }
]
```
Notes:
- `rt_per_person` is the **round-trip** price for **one** person. If you could only get a
  one-way fare, set `"is_round_trip": false` and the gate will double it.
- `nightly` is per room/unit (not per person) — the gate multiplies it by nights, not people.
- Always include `source_urls` so the final output is auditable.
- You may price only some candidates and still proceed; the gate just skips un-priced ones
  (`no_price_data`). Aim to price all 8.

When done, save the list and continue to [03-gate.md](03-gate.md).
