#!/usr/bin/env python3
"""vacation-finder — deterministic helper for the budget-first trip finder.

Stdlib only (no pip installs). Three stages, each reads/writes JSON so the host
LLM carries only compact summaries + file paths in context (token-efficient):

    prescreen     validate the form, rank ~8 candidate destinations, create state
    record-prices merge host-read live prices (from Playwright) into state
    gate          THE budget gate: transport+lodging vs budget -> viable/stretch output

The budget math lives in pure functions (compute_costs / classify) so it is unit
tested without any I/O. cost_index is used ONLY for cheap pre-screening; the real
gate always runs on live prices.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.parse
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SEARCHES_DIR = ROOT / "searches"
DEST_FILE = DATA_DIR / "destinations.json"

PRE_GATE_MAX_RATIO = 1.20   # keep candidates whose rough prior is within 120% of budget
MAX_CANDIDATES = 8          # cap before any (expensive) live pricing
STRETCH_FRACTION = 0.25     # a FAIL within 25% over budget is a "stretch" option
MIN_VIABLE = 3              # target number of viable plans


# --------------------------------------------------------------------------- #
# Pure budget math (unit-tested, no I/O)
# --------------------------------------------------------------------------- #
def compute_costs(transport_rt_per_person, transport_is_round_trip, nightly_lodging,
                  trip_nights, group_size, total_budget, buffer_pct):
    """Return the full cost breakdown for one destination. All money rounded to cents."""
    if trip_nights < 1:
        raise ValueError("trip_nights must be >= 1")
    if group_size < 1:
        raise ValueError("group_size must be >= 1")
    if total_budget <= 0:
        raise ValueError("total_budget must be > 0")

    buffer_pct = min(max(float(buffer_pct), 0.0), 50.0)  # clamp absurd values

    per_person = transport_rt_per_person if transport_is_round_trip else transport_rt_per_person * 2
    transport_total = per_person * group_size
    lodging_total = nightly_lodging * trip_nights          # per room/unit, not per person
    subtotal = transport_total + lodging_total
    buffer_amount = total_budget * buffer_pct / 100.0
    grand_total = subtotal + buffer_amount

    gate = "PASS" if grand_total <= total_budget else "FAIL"
    shortfall = max(0.0, grand_total - total_budget)
    remaining = max(0.0, total_budget - grand_total)
    utilization_pct = grand_total / total_budget * 100.0
    minimum_budget_needed = subtotal * (1.0 + buffer_pct / 100.0)

    r = lambda x: round(x, 2)
    return {
        "gate": gate,
        "transport_total": r(transport_total),
        "transport_per_person": r(per_person),
        "lodging_total": r(lodging_total),
        "subtotal": r(subtotal),
        "buffer": r(buffer_amount),
        "grand_total": r(grand_total),
        "remaining": r(remaining),
        "shortfall": r(shortfall),
        "per_person": r(grand_total / group_size),
        "utilization_pct": round(utilization_pct, 1),
        "minimum_budget_needed": r(minimum_budget_needed),
    }


def classify(breakdown, total_budget):
    """PASS -> 'viable'; FAIL within STRETCH_FRACTION over budget -> 'stretch'; else 'over'."""
    if breakdown["gate"] == "PASS":
        return "viable"
    if breakdown["shortfall"] <= STRETCH_FRACTION * total_budget:
        return "stretch"
    return "over"


# --------------------------------------------------------------------------- #
# Form validation / normalization
# --------------------------------------------------------------------------- #
def _is_date(s):
    try:
        dt.date.fromisoformat(s)
        return True
    except (ValueError, TypeError):
        return False


def normalize_form(form):
    """Apply defaults, derive return_date, and validate. Raises ValueError on bad input."""
    if not isinstance(form, dict):
        raise ValueError("form must be a JSON object")

    spec = {
        "origin": form.get("origin", "Paris"),
        "origin_rail": form.get("origin_rail", "Paris (intramuros)"),
        "origin_airports": form.get("origin_airports", ["CDG", "ORY", "BVA"]),
        "tourism_scope": form.get("tourism_scope", "both"),
        "depart_date": form.get("depart_date"),
        "return_date": form.get("return_date"),
        "trip_nights": form.get("trip_nights"),
        "flexible_days": int(form.get("flexible_days", 0)),
        "total_budget": form.get("total_budget"),
        "currency": form.get("currency", "EUR"),
        "group_adults": int(form.get("group_adults", 2)),
        "group_children": int(form.get("group_children", 0)),
        "lodging_style": form.get("lodging_style", "mid"),
        "region_filter": form.get("region_filter", []) or [],
        "vibe_filter": form.get("vibe_filter", []) or [],
        "max_transport_hours": form.get("max_transport_hours"),
        "budget_buffer_pct": float(form.get("budget_buffer_pct", 10)),
    }

    if spec["tourism_scope"] not in ("domestic", "international", "both"):
        raise ValueError("tourism_scope must be domestic | international | both")
    if not _is_date(spec["depart_date"]):
        raise ValueError("depart_date must be an ISO-8601 date (YYYY-MM-DD)")
    if not isinstance(spec["trip_nights"], int) or spec["trip_nights"] < 1:
        raise ValueError("trip_nights must be an integer >= 1")
    if not isinstance(spec["total_budget"], (int, float)) or spec["total_budget"] <= 0:
        raise ValueError("total_budget must be a number > 0")
    if spec["group_adults"] < 1:
        raise ValueError("group_adults must be >= 1")
    if spec["lodging_style"] not in ("shoestring", "mid", "premium"):
        raise ValueError("lodging_style must be shoestring | mid | premium")

    depart = dt.date.fromisoformat(spec["depart_date"])
    if spec["return_date"]:
        if not _is_date(spec["return_date"]):
            raise ValueError("return_date must be an ISO-8601 date")
        ret = dt.date.fromisoformat(spec["return_date"])
        if ret <= depart:
            raise ValueError("return_date must be after depart_date")
        spec["trip_nights"] = (ret - depart).days
    else:
        spec["return_date"] = (depart + dt.timedelta(days=spec["trip_nights"])).isoformat()

    return spec


def group_size(spec):
    return spec["group_adults"] + spec["group_children"]


# --------------------------------------------------------------------------- #
# Pre-screening (cheap cost-index pre-gate -> top candidates)
# --------------------------------------------------------------------------- #
def _lodging_for_style(dest, style):
    return {"shoestring": dest["lodging_low_eur"],
            "mid": dest["lodging_mid_eur"],
            "premium": dest["lodging_high_eur"]}.get(style, dest["lodging_mid_eur"])


def rank_candidates(spec, dataset):
    ref_budget = dataset.get("reference_budget_eur", 4000)
    nights = spec["trip_nights"]
    scope = spec["tourism_scope"]
    region_filter = set(spec["region_filter"])
    vibe_filter = set(spec["vibe_filter"])
    max_hours = spec["max_transport_hours"]

    ranked = []
    for d in dataset["destinations"]:
        if scope == "domestic" and not d["domestic"]:
            continue
        if scope == "international" and d["domestic"]:
            continue
        # region_filter applies to international candidates only; domestic always kept
        if region_filter and not d["domestic"] and d["region"] not in region_filter:
            continue
        if vibe_filter and not (vibe_filter & set(d["vibe"])):
            continue
        if max_hours is not None and d["est_transport_hours"] > max_hours:
            continue

        prior = d["cost_index"] * ref_budget * (nights / 7.0)
        ratio = prior / spec["total_budget"]
        if ratio > PRE_GATE_MAX_RATIO:
            continue

        cand = {
            "id": d["id"], "city": d["city"], "country": d["country"],
            "region": d["region"], "transport_mode": d["transport_mode"],
            "domestic": d["domestic"], "vibe": d["vibe"],
            "est_transport_hours": d["est_transport_hours"],
            "cost_index": d["cost_index"],
            "est_prior_eur": round(prior, 0),
            "pre_gate_ratio": round(ratio, 3),
            "lodging_style_prior_eur": _lodging_for_style(d, spec["lodging_style"]),
            "probe_urls": _build_probe_urls(spec, d, dataset["probe_templates"]),
        }
        ranked.append(cand)

    ranked.sort(key=lambda c: c["pre_gate_ratio"])
    return ranked[:MAX_CANDIDATES]


def _build_probe_urls(spec, dest, templates):
    q = urllib.parse.quote(dest["booking_query"])
    subs = {
        "QUERY": q,
        "DEPART": spec["depart_date"],
        "RETURN": spec["return_date"],
        "CHECKIN": spec["depart_date"],
        "CHECKOUT": spec["return_date"],
        "ADULTS": str(spec["group_adults"]),
        "CHILDREN": str(spec["group_children"]),
    }

    def fill(tmpl):
        out = tmpl
        for k, v in subs.items():
            out = out.replace("{" + k + "}", v)
        return out

    if dest["transport_mode"] == "train":
        transport = [fill(u) for u in templates["train"].values()]
    else:
        transport = [fill(u) for u in templates["flight"].values()]
    lodging = fill(next(iter(templates["lodging"].values())))
    return {"transport": transport, "lodging": lodging}


# --------------------------------------------------------------------------- #
# State I/O
# --------------------------------------------------------------------------- #
def _now():
    return dt.datetime.now().isoformat(timespec="seconds")


def _search_id(spec):
    origin = (spec["origin"] or "trip").lower().replace(" ", "-")[:12]
    return f"search-{origin}-{spec['depart_date']}-{uuid.uuid4().hex[:4]}"


def _state_path(search_id):
    return SEARCHES_DIR / f"{search_id}.json"


def load_state(path):
    p = Path(path)
    if not p.exists():
        raise ValueError(f"search state not found: {path}")
    return json.loads(p.read_text(encoding="utf-8"))


def save_state(state):
    SEARCHES_DIR.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = _now()
    p = _state_path(state["search_id"])
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


# --------------------------------------------------------------------------- #
# Stage commands
# --------------------------------------------------------------------------- #
def cmd_prescreen(args):
    form = json.loads(Path(args.form).read_text(encoding="utf-8"))
    spec = normalize_form(form)
    dataset = json.loads(DEST_FILE.read_text(encoding="utf-8"))
    candidates = rank_candidates(spec, dataset)
    if not candidates:
        return {"error": "no candidate destinations matched the filters + pre-gate",
                "hint": "raise total_budget, relax vibe/region filters, or widen tourism_scope"}, 1

    search_id = _search_id(spec)
    state = {
        "search_id": search_id, "schema_version": 1, "stage": "prescreened",
        "created_at": _now(), "updated_at": _now(),
        "spec": spec, "candidates": candidates, "prices": {}, "screen_results": None,
    }
    path = save_state(state)
    return {
        "search_id": search_id,
        "state_file": str(path),
        "candidate_count": len(candidates),
        "candidates": [
            {"id": c["id"], "city": c["city"], "country": c["country"],
             "transport_mode": c["transport_mode"], "domestic": c["domestic"],
             "pre_gate_ratio": c["pre_gate_ratio"], "probe_urls": c["probe_urls"]}
            for c in candidates
        ],
        "message": (f"{len(candidates)} candidates ready. Read live prices for each via "
                    "Playwright, then call record-prices."),
    }, 0


def cmd_record_prices(args):
    state = load_state(args.search)
    raw = args.json
    if raw.startswith("@"):
        raw = Path(raw[1:]).read_text(encoding="utf-8")
    prices = json.loads(raw)
    if isinstance(prices, dict):
        prices = [prices]

    known = {c["id"] for c in state["candidates"]}
    recorded, unknown = [], []
    for rec in prices:
        cid = rec.get("id")
        if cid not in known:
            unknown.append(cid)
            continue
        rec = dict(rec)
        rec["read_at"] = rec.get("read_at") or _now()
        state["prices"][cid] = rec
        recorded.append(cid)

    state["stage"] = "priced" if len(state["prices"]) >= len(known) else "pricing"
    save_state(state)
    missing = sorted(known - set(state["prices"].keys()))
    return {
        "search_id": state["search_id"],
        "recorded": recorded,
        "unknown_ids": unknown,
        "missing_ids": missing,
        "priced": len(state["prices"]),
        "candidates": len(known),
        "message": ("all candidates priced — run gate" if not missing
                    else f"{len(missing)} candidates still need prices: {missing}"),
    }, 0


def _plan_from(state, cand, rec, breakdown):
    t = rec.get("transport", {})
    return {
        "id": cand["id"],
        "destination": f"{cand['city']}, {cand['country']}",
        "transport_mode": cand["transport_mode"],
        "domestic": cand["domestic"],
        "transport": {
            "carrier": t.get("carrier"),
            "rt_per_person": t.get("rt_per_person"),
            "group_total": breakdown["transport_total"],
            "outbound": t.get("outbound"),
            "inbound": t.get("inbound"),
        },
        "lodging": {
            "name": rec.get("lodging", {}).get("name"),
            "nightly": rec.get("lodging", {}).get("nightly"),
            "nights": state["spec"]["trip_nights"],
            "total": breakdown["lodging_total"],
            "stars": rec.get("lodging", {}).get("stars"),
            "area": rec.get("lodging", {}).get("area"),
        },
        "totals": {k: breakdown[k] for k in
                   ("transport_total", "lodging_total", "subtotal", "buffer",
                    "grand_total", "per_person", "remaining", "utilization_pct")},
        "deals": rec.get("deals", []),
        "source_urls": rec.get("source_urls", []),
    }


def cmd_gate(args):
    state = load_state(args.search)
    spec = state["spec"]
    gs = group_size(spec)
    cand_by_id = {c["id"]: c for c in state["candidates"]}

    viable, stretch, no_price = [], [], []
    cheapest = None  # (grand_total, plan, minimum_budget_needed) for budget_too_low
    results = []

    for cid, cand in cand_by_id.items():
        rec = state["prices"].get(cid)
        if not rec:
            no_price.append(cid)
            continue
        t = rec.get("transport", {})
        breakdown = compute_costs(
            transport_rt_per_person=float(t.get("rt_per_person", 0) or 0),
            transport_is_round_trip=bool(t.get("is_round_trip", True)),
            nightly_lodging=float(rec.get("lodging", {}).get("nightly", 0) or 0),
            trip_nights=spec["trip_nights"], group_size=gs,
            total_budget=spec["total_budget"], buffer_pct=spec["budget_buffer_pct"],
        )
        kind = classify(breakdown, spec["total_budget"])
        plan = _plan_from(state, cand, rec, breakdown)
        results.append({"id": cid, "gate": breakdown["gate"], "kind": kind,
                        "grand_total": breakdown["grand_total"],
                        "utilization_pct": breakdown["utilization_pct"]})

        if kind == "viable":
            viable.append((breakdown["utilization_pct"], plan))
        elif kind == "stretch":
            plan = dict(plan)
            plan["shortfall"] = breakdown["shortfall"]
            plan["minimum_budget_needed"] = breakdown["minimum_budget_needed"]
            plan["suggestions"] = _suggestions(cand, rec, breakdown, spec)
            stretch.append((breakdown["shortfall"], plan))

        if cheapest is None or breakdown["grand_total"] < cheapest[0]:
            cheapest = (breakdown["grand_total"], plan, breakdown["minimum_budget_needed"])

    viable.sort(key=lambda x: x[0])     # ascending utilization = best value first
    stretch.sort(key=lambda x: x[0])    # ascending shortfall
    viable_plans = [p for _, p in viable]
    stretch_plans = [p for _, p in stretch]
    for i, p in enumerate(viable_plans, 1):
        p["rank"] = i

    if viable_plans:
        status = "viable"
        msg = (f"{len(viable_plans)} viable destination(s) within "
               f"{spec['currency']} {spec['total_budget']:.0f}, ranked by value.")
        if len(viable_plans) < MIN_VIABLE and stretch_plans:
            msg += f" Plus {len(stretch_plans)} stretch option(s) just over budget."
    elif stretch_plans:
        status = "stretch_only"
        msg = (f"No destination fully passed, but {len(stretch_plans)} are within "
               f"{int(STRETCH_FRACTION*100)}% over budget (see minimum_budget_needed).")
    elif cheapest is not None:
        status = "budget_too_low"
        msg = (f"Budget too low for any priced candidate. Cheapest is "
               f"{cheapest[1]['destination']} needing at least "
               f"{spec['currency']} {cheapest[2]:.0f}.")
    else:
        status = "no_prices"
        msg = "No priced candidates yet — run record-prices first."

    output = {
        "search_id": state["search_id"],
        "generated_at": _now(),
        "currency": spec["currency"],
        "budget": {
            "total": spec["total_budget"],
            "buffer_pct": spec["budget_buffer_pct"],
            "spendable": round(spec["total_budget"] * (1 - min(spec["budget_buffer_pct"], 50) / 100.0), 2),
        },
        "trip": {"origin": spec["origin"], "depart_date": spec["depart_date"],
                 "return_date": spec["return_date"], "nights": spec["trip_nights"],
                 "group_adults": spec["group_adults"], "group_children": spec["group_children"],
                 "tourism_scope": spec["tourism_scope"]},
        "status": status,
        "viable_plans": viable_plans,
        "stretch_plans": stretch_plans,
        "no_price_data": no_price,
        "message": msg,
    }
    if status == "budget_too_low" and cheapest is not None:
        output["cheapest_option"] = {
            "destination": cheapest[1]["destination"],
            "minimum_budget_needed": cheapest[2],
        }

    state["stage"] = "gated"
    state["screen_results"] = {"screened_at": _now(), "status": status, "results": results}
    save_state(state)
    out_path = _state_path(state["search_id"]).with_suffix("").as_posix() + ".output.json"
    Path(out_path).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "search_id": state["search_id"],
        "output_file": out_path,
        "status": status,
        "viable_count": len(viable_plans),
        "stretch_count": len(stretch_plans),
        "no_price_count": len(no_price),
        "top_viable": [{"rank": p["rank"], "destination": p["destination"],
                        "grand_total": p["totals"]["grand_total"],
                        "utilization_pct": p["totals"]["utilization_pct"]}
                       for p in viable_plans[:5]],
        "message": msg,
    }, 0


def _suggestions(cand, rec, breakdown, spec):
    tips = []
    nightly = rec.get("lodging", {}).get("nightly")
    if nightly:
        save = round((nightly * 0.35) * spec["trip_nights"], 0)
        tips.append(f"a shoestring stay (~-35%/night) could save ~{spec['currency']} {save:.0f}")
    if spec["flexible_days"] == 0:
        tips.append("allow flexible_days to catch cheaper fares")
    if not cand["domestic"]:
        tips.append("try a secondary airport (e.g. BVA) or shoulder-season dates")
    return tips


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None):
    parser = argparse.ArgumentParser(description="vacation-finder budget-first helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prescreen", help="validate form + rank candidate destinations")
    p.add_argument("--form", required=True, help="path to the search form JSON")
    p.set_defaults(func=cmd_prescreen)

    p = sub.add_parser("record-prices", help="merge live prices into a search state")
    p.add_argument("--search", required=True, help="path to searches/{id}.json")
    p.add_argument("--json", required=True, help="inline JSON list or @path/to/prices.json")
    p.set_defaults(func=cmd_record_prices)

    p = sub.add_parser("gate", help="run the budget gate and write the output JSON")
    p.add_argument("--search", required=True, help="path to searches/{id}.json")
    p.set_defaults(func=cmd_gate)

    args = parser.parse_args(argv)
    try:
        result, code = args.func(args)
    except ValueError as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:  # noqa: BLE001 — surface as usage error with context
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
