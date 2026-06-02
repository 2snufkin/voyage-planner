# vacation-finder — TODO

Two tracks: **Audit** (fix what's broken or wrongly assumed) then **Expand** (destination
coverage + passport/visa filtering). Do the audit first — it's cheaper to fix logic before
adding data.

---

## Track 1 — Audit: over-engineering, gaps, assumptions that won't work

### 1.1 `flexible_days` is a ghost field
**Problem:** `flexible_days` is in the schema, the example form, and the README — but
`vacation.py prescreen` and the probe URLs never use it. The field is collected and ignored.
**Fix:** Either (a) wire it up: probe URLs for `±flexible_days` and surface the cheapest
date window found, or (b) remove it from the schema/form/README to stop promising something
that doesn't exist. Option (b) is cheaper for now.

### 1.2 Train probe URLs are homepages, not deep-links
**Problem:** `probe_templates.train` just points to `https://www.sncf-connect.com/app/home/search`
and `https://www.ouigo.com/` — plain homepages. The LLM has to navigate and fill in
origin/destination/dates manually. This is slower, more fragile, and the instructions in
`02-price.md` gloss over the actual UI interaction.
**Fix:** In `02-price.md`, add step-by-step navigation instructions for each site's search
form (origin field → city field → dates → passengers → search). OUIGO and SNCF have had
bot-detection; note that Playwright's `--user-data-dir` helps by preserving cookies.

### 1.3 Google Flights natural-language deep-link is unreliable
**Problem:** `https://www.google.com/travel/flights?q=Flights%20from%20Paris%20to%20{QUERY}...`
is a natural-language query. Google sometimes ignores the dates or mis-parses the city.
**Fix:** Replace with the structured form:
`https://www.google.com/travel/flights#flt={ORIGIN_IATA}.{DEST_IATA}.{DEPART_YMMDD}*{DEST_IATA}.{ORIGIN_IATA}.{RETURN_YMMDD};c:EUR;e:1;sd:1;t:f`
This uses IATA codes and structured date format — far more reliable. Requires the form to
have `origin_iata` (add `CDG` as a sensible default for Paris).

### 1.4 `group_children` transport cost is wrong for trains
**Problem:** `compute_costs` multiplies `group_size = group_adults + group_children` by
`transport_rt_per_person`. For trains in France, children under 12 travel at half-price (or
free under 4), not at adult fare. The gate math systematically over-estimates family trip
costs when children are in the party.
**Fix:** Add `group_children_age_avg` to the form (optional, default `null`). In
`compute_costs`, accept a `children_discount` factor (0.5 by default for trains, 1.0 for
flights since most airlines charge full fare). Apply in the gate, document in README.
*Or* simplest fix: add a note to `02-price.md` telling the LLM to record the per-person
fare as the adult fare only, and set `group_size = group_adults` for transport cost,
with children as a note. Discuss with user what's right for their use-case.

### 1.5 Booking.com "lowest price" includes sponsored results
**Problem:** Booking.com's default `?order=price` still shows sponsored properties at the
top. The LLM will likely report the first price it sees, which may be a sponsored premium
property, not the cheapest.
**Fix:** In `02-price.md`, add an instruction: "scroll past any 'Sponsored' or 'Featured'
labels, read the first non-sponsored property matching the `lodging_style` tier." Also note
that "price per night" on the list view excludes taxes — instruct the LLM to add "includes
taxes and fees" view or note the caveat in source data.

### 1.6 `prices.json` — no file path convention specified
**Problem:** `02-price.md` says "save the list" but doesn't say where. The LLM will invent
a path. `record-prices` accepts `--json @path`, but there's no standard name.
**Fix:** Standardise the path in the runbook: `searches/{search_id}-prices.json`. Add one
line to `02-price.md` and `03-gate.md`.

### 1.7 `budget_tier` mapping for `/vacation-planner` handoff is inverted
**Problem:** `04-present.md` says `utilization_pct <= 50 → premium`. But 50 % utilization
means the trip cost 50 % of the budget — it was *cheap*, not premium. `budget_tier` in
the vacation-planner describes the *style of hotels booked*, not the remaining budget.
**Fix:** Change the logic: map the `lodging_style` from the search form directly to
`budget_tier` (`shoestring→shoestring`, `mid→mid`, `premium→premium`). Drop the
utilization inference entirely.

### 1.8 Train destination `id` codes clash conceptually with IATA
**Problem:** International destinations use real IATA codes (BCN, MAD…). Domestic French
destinations use invented 4-letter codes (LYON, MARS, BORD…) that look like IATA but
aren't. The LLM sees the same `id` field for both and may confuse them when building
flight deep-links.
**Fix:** Add a field `"id_type": "iata" | "custom"` to each destination, and update
`02-price.md` to note: "for train destinations, `id` is a custom label, not an IATA code;
do not use it in flight URLs."

### 1.9 No mid-run crash recovery for Playwright pricing
**Problem:** If the host crashes or the user cancels after pricing 4 of 8 candidates, the
partial work is in `state.prices` but the runbook provides no "resume from partial prices"
step.
**Fix:** `record-prices` already supports partial batches (it appends, not overwrites).
Add a sentence to `02-price.md`: "If you are interrupted, re-run `record-prices` with only
the new prices — already-recorded candidates are preserved." This costs nothing to implement.

### 1.10 OUIGO and SNCF bot detection
**Problem:** Both sites have anti-bot measures that may block a headless Playwright session.
The Javello browser-profile directory helps (persistent cookies/session), but a fresh
`.browser-profile` starts clean and may hit CAPTCHAs.
**Fix (pragmatic):** In `02-price.md`, note that if a CAPTCHA appears the user should
manually solve it once with the Playwright browser visible, or use SNCF's API-friendly
partner sites (e.g. Trainline) as a fallback. Add Trainline as an alternative probe URL
for train candidates.

---

## Track 2 — Destinations: coverage gaps + passport/visa filtering

### 2.1 Passport / nationality field (CRITICAL — missing from schema)
**Problem:** The search form has no `passport` / `nationality` field. The tool currently
proposes **every destination in the dataset** to every user, including:
- Countries that require visas (which might be obtainable but add cost/time).
- Countries with entry restrictions for specific nationalities (e.g. some Arab states won't
  admit Israeli passport holders; Kosovo is not recognised by several countries; etc.).
- Countries where your passport's country has travel warnings or diplomatic issues.

**Fix — three-step:**

**Step 2.1a** — Add to `data/search.schema.json`:
```json
"passport": {
  "type": "string",
  "description": "Your passport's country (e.g. 'France', 'Israel', 'Russia'). Used to filter out destinations requiring a visa or with entry restrictions.",
  "default": "France"
}
```
Add to `search.example.json`: `"passport": "France"`.

**Step 2.1b** — Add a `visa_free_for` array (list of passport nationalities that enter
visa-free) and an optional `entry_restricted_for` array (nationalities refused entry) to
each destination in `destinations.json`. Start with the most common European passports
(`France`, `Germany`, `UK`, `Spain`, `Italy`, `Netherlands`, `Belgium`) and the most common
non-EU ones (`US`, `Israel`, `Russia`, `Turkey`, `China`).

Example entry:
```json
"visa_free_for": ["EU", "UK", "US"],
"entry_restricted_for": ["Israel"]
```

**Step 2.1c** — In `rank_candidates()` in `vacation.py`, add a filter step:
- If `passport` is in `entry_restricted_for` → hard-exclude.
- If `passport` NOT in `visa_free_for` and not `"EU"` (when `passport` is an EU member
  country) → flag with `"visa_required": true` in the candidate output, so the LLM can
  mention it, but do NOT hard-exclude (a visa is costly/slow, not impossible).

### 2.2 Greek islands — multiple gaps
**Present:** Mykonos (JMK) ✓, Santorini (JTR) ✓.
**Missing:** Crete (Heraklion HER + Chania CHQ), Rhodes (RHO), Corfu (CFU), Kos (KGS),
Zakynthos/Zante (ZTH), Kefalonia (EFL), Lesbos (MJT), Skiathos (JSI).
These are among the most-searched package destinations from France in summer.
**Fix:** Add at minimum HER, RHO, CFU, KGS, ZTH (5 entries).

### 2.3 Spanish islands — Menorca missing, Mallorca labelled wrong
**Present:** Palma de Mallorca (PMI) ✓, Ibiza (IBZ) ✓, Tenerife (TFS) ✓.
**Missing:** Menorca (MAH), Gran Canaria (LPA), Fuerteventura (FUE), Lanzarote (ACE),
La Gomera / La Palma (no airport, skip).
**Note on naming:** Users search "Majorca" not "Palma de Mallorca" — add `"aliases": ["Majorca"]`
field (or put it in `booking_query`) so pre-screen vibe/note matching works on the common name.
**Fix:** Add MAH, LPA, FUE, ACE.

### 2.4 Mediterranean / Adriatic islands — several gaps
- **Cyprus** (LCA/Larnaca) — popular from France, visa-free, mild winters.
- **Malta** — already present ✓ (MLA).
- **Sardinia** (CAG) — Italian island, very popular from Paris.
- **Sicily** (CTA/Catania) — popular; distinct from mainland Italy.
- **Montenegro** (TGD/Podgorica or TIV/Tivat) — Adriatic budget gem.
- **Albania** (TIA) — emerging, very cheap, Adriatic coast.
- **North Macedonia** (SKP) — minor gap, mainly for history/nature travellers.
**Fix:** Add at minimum CTA, CAG, LCA, TGD/TIV.

### 2.5 Middle East and Caucasus — thin coverage
**Present:** Istanbul (IST) ✓, Dubai (DXB) ✓.
**Missing for popular leisure travel:**
- **Georgia** (TBS/Tbilisi) — booming, visa-free for EU, amazing food/wine/mountains.
- **Armenia** (EVN/Yerevan) — niche but growing.
- **Jordan** (AMM) — Petra, Wadi Rum, visa-on-arrival for most EU.
- **Israel** (TLV) — only when `passport` doesn't restrict entry.
- **Oman** (MCT) — upmarket, safe, interesting.
- **Saudi Arabia** (RUH/JED) — tourist e-visa since 2019; niche but growing.
**Fix:** Add at minimum TBS, AMM, MCT (3 entries; conditionally TLV).

### 2.6 North Africa — Morocco has only RAK and TNG
**Present:** Marrakech (RAK) ✓, Tangier (TNG) ✓, Tunis (TUN) ✓, Cairo (CAI) ✓.
**Missing:** Agadir (AGA) — beach holiday, very popular from France; Fes (FEZ) — culture;
Casablanca (CMN) — business/gateway; Djerba (DJE) — Tunisia beach; Hurghada (HRG) /
Sharm el-Sheikh (SSH) — Red Sea beach.
**Fix:** Add AGA, FEZ, HRG (or SSH), DJE (4 entries).

### 2.7 West / Central / East Africa — very thin
**Present:** Dakar (DSS) ✓, Nairobi (NBO) ✓, Zanzibar (ZNZ) ✓, Cape Town (CPT) ✓.
**Missing (popular from France):** Reunion Island ✓ (already added as RUN), but also:
- **Mauritius** ✓ (MRU) — already there.
- **Madagascar** (TNR) — niche, French-speaking.
- **Ethiopia** (ADD) — growing tourism; Lalibela, Simien Mountains.
- **Rwanda** (KGL) — gorilla trekking; visa-on-arrival.
- **Ghana** (ACC) — English-speaking, welcoming for African heritage tourism.
**Fix:** Add ADD, KGL (2 minimum).

### 2.8 South / Central America — thin
**Present:** Rio (GIG) ✓, Buenos Aires (EZE) ✓, Lima (LIM) ✓, Cartagena (CTG) ✓.
**Missing:** Bogotá (BOG) — well-connected, growing; São Paulo (GRU) — transit hub;
Medellín (MDE) — popular city; Cusco (CUZ) — Machu Picchu gateway (note high altitude);
Panama City (PTY) — hub, Canal; Costa Rica: San José already ✓ (SJO).
**Fix:** Add CUZ, BOG, MDE (3 entries; mention altitude warning for CUZ).

### 2.9 Caribbean — French DOM/TOM are visa-free for French passports
**Present:** Havana (HAV) ✓, Punta Cana (PUJ) ✓.
**Missing:** Guadeloupe (PTP), Martinique (FDF) — French overseas departments: no visa,
EUR currency, French health card valid → highly relevant for French passport holders.
Also: Jamaica (KIN/MBJ), Barbados (BGI), Trinidad (POS), Curaçao (CUR), Aruba (AUA),
St. Lucia (UVF), Dominican Republic: Santo Domingo (SDQ).
**Fix:** Add PTP, FDF (French DOM — must be flagged as `"domestic_equivalent_for": ["France"]`
in the data since they're legally domestic for French citizens), plus MBJ and BGI.

### 2.10 Oceania — completely absent
**Present:** Nothing.
**Missing:** Sydney (SYD), Melbourne (MEL), Auckland (AKL), Bali ✓ (but that's SE Asia).
These are very long-haul (20+ hours from Paris) and expensive but popular for 2-week+ trips.
If `max_transport_hours` is not set, they should be proposable.
**Fix:** Add SYD, MEL, AKL (3 entries; mark `est_transport_hours ≈ 21`).

### 2.11 Central Asia — completely absent
**Present:** Nothing.
**Missing:** Uzbekistan (TAS/Samarkand SKD) — massive growth in cultural tourism; visa-free
for many EU passports since 2022. Unique Silk Road cities (Samarkand, Bukhara, Khiva).
**Fix:** Add TAS + SKD as a combined entry (1–2 entries).

### 2.12 Balkans — thin
**Present:** Belgrade (BEG) ✓, Bucharest (OTP) ✓, Sofia (SOF) ✓, Dubrovnik (DBV) ✓,
Split (SPU) ✓, Ljubljana (LJU) ✓.
**Missing:** Sarajevo (SJJ), Tirana (TIA/Albania), Skopje (SKP), Ohrid (OHD),
Mostar (no airport — add as day trip note), Kosovo/Pristina (PRN).
**Fix:** Add SJJ, OHD, PRN (3 entries; note Kosovo passport restriction for Serbian passport
holders in `entry_restricted_for`).

---

## Summary / priority order

| # | Task | Effort | Impact |
|---|---|---|---|
| 1 | **2.1 Add `passport` field + visa filtering** | Medium | Critical — without it the tool can propose countries the user literally cannot enter |
| 2 | **1.7 Fix `budget_tier` mapping** | Trivial | Prevents bad handoff to `/vacation-planner` |
| 3 | **1.6 Standardise `prices.json` path** | Trivial | Prevents LLM from inventing paths |
| 4 | **1.3 Fix Google Flights deep-link** | Small | Makes flight pricing much more reliable |
| 5 | **2.2 Greek islands (HER, RHO, CFU, KGS, ZTH)** | Small | High-demand missing destinations |
| 6 | **2.3 Spanish islands (MAH, LPA, FUE, ACE) + Majorca alias** | Small | Same |
| 7 | **2.9 French DOM (PTP, FDF) + visa-free flag** | Small | Particularly relevant for French passports |
| 8 | **1.1 Remove or wire up `flexible_days`** | Small | Stop promising a ghost feature |
| 9 | **1.4 Children transport discount** | Medium | Budget accuracy for families |
| 10 | **1.5 Booking.com sponsored results** | Trivial | Add one instruction line |
| 11 | **2.4 Mediterranean gaps (CAG, CTA, LCA, TGD)** | Small | Coverage |
| 12 | **2.5 Caucasus / Middle East (TBS, AMM, MCT)** | Small | Coverage |
| 13 | **2.6 Morocco/Africa gaps (AGA, FEZ, HRG, DJE)** | Small | Coverage |
| 14 | **2.8–2.12 Americas / Oceania / Central Asia** | Medium | Long-tail coverage |
| 15 | **1.2 SNCF/OUIGO navigation instructions** | Medium | Reliability |
| 16 | **1.9 Crash recovery note in runbook** | Trivial | Usability |
| 17 | **1.10 Anti-bot / Trainline fallback** | Medium | Reliability on OUIGO |
