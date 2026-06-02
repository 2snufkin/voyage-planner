"""Unit tests for form normalization + candidate pre-screening + the gate stage."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vacation  # noqa: E402
from vacation import normalize_form, rank_candidates  # noqa: E402

DATASET = json.loads((Path(vacation.DEST_FILE)).read_text(encoding="utf-8"))


def base_form(**over):
    f = {"depart_date": "2026-08-15", "trip_nights": 7, "total_budget": 1500}
    f.update(over)
    return f


# ----------------------------- normalize_form ------------------------------ #
def test_defaults_applied():
    spec = normalize_form(base_form())
    assert spec["origin"] == "Paris"
    assert spec["tourism_scope"] == "both"
    assert spec["group_adults"] == 2
    assert spec["budget_buffer_pct"] == 10


def test_return_date_derived_from_nights():
    spec = normalize_form(base_form(trip_nights=5))
    assert spec["return_date"] == "2026-08-20"


def test_return_date_sets_nights():
    spec = normalize_form(base_form(return_date="2026-08-20"))
    assert spec["trip_nights"] == 5


def test_bad_scope_rejected():
    with pytest.raises(ValueError):
        normalize_form(base_form(tourism_scope="moon"))


def test_past_or_bad_date_rejected():
    with pytest.raises(ValueError):
        normalize_form(base_form(depart_date="not-a-date"))


def test_inverted_dates_rejected():
    with pytest.raises(ValueError):
        normalize_form(base_form(depart_date="2026-08-15", return_date="2026-08-10"))


def test_zero_budget_rejected():
    with pytest.raises(ValueError):
        normalize_form(base_form(total_budget=0))


# ----------------------------- rank_candidates ----------------------------- #
def test_returns_at_most_max_candidates():
    spec = normalize_form(base_form(total_budget=5000))
    cands = rank_candidates(spec, DATASET)
    assert 1 <= len(cands) <= vacation.MAX_CANDIDATES


def test_sorted_ascending_by_ratio():
    spec = normalize_form(base_form(total_budget=5000))
    cands = rank_candidates(spec, DATASET)
    ratios = [c["pre_gate_ratio"] for c in cands]
    assert ratios == sorted(ratios)


def test_domestic_scope_only_trains():
    spec = normalize_form(base_form(tourism_scope="domestic"))
    cands = rank_candidates(spec, DATASET)
    assert cands and all(c["domestic"] and c["transport_mode"] == "train" for c in cands)


def test_international_scope_excludes_domestic():
    spec = normalize_form(base_form(tourism_scope="international", total_budget=2500))
    cands = rank_candidates(spec, DATASET)
    assert cands and all(not c["domestic"] for c in cands)


def test_both_scope_can_mix():
    spec = normalize_form(base_form(tourism_scope="both", total_budget=3000))
    cands = rank_candidates(spec, DATASET)
    modes = {c["transport_mode"] for c in cands}
    # with a generous budget the merged pool should be able to include trains
    assert "train" in modes or any(c["domestic"] for c in cands)


def test_low_budget_excludes_expensive():
    spec = normalize_form(base_form(total_budget=600, tourism_scope="international"))
    cands = rank_candidates(spec, DATASET)
    # Maldives (cost_index 0.80) must never survive a 600 EUR pre-gate
    assert all(c["id"] != "MLE" for c in cands)


def test_vibe_filter_applied():
    spec = normalize_form(base_form(vibe_filter=["ski"], total_budget=4000))
    cands = rank_candidates(spec, DATASET)
    assert cands and all("ski" in c["vibe"] for c in cands)


def test_max_hours_filter_applied():
    spec = normalize_form(base_form(max_transport_hours=2.0, total_budget=4000))
    cands = rank_candidates(spec, DATASET)
    assert all(c["est_transport_hours"] <= 2.0 for c in cands)


def test_probe_urls_built():
    spec = normalize_form(base_form())
    cands = rank_candidates(spec, DATASET)
    c = cands[0]
    assert c["probe_urls"]["transport"]
    assert "booking.com" in c["probe_urls"]["lodging"]
    assert "checkin=2026-08-15" in c["probe_urls"]["lodging"]


# ------------------------------ end-to-end gate ---------------------------- #
def test_gate_end_to_end(tmp_path, monkeypatch):
    """prescreen -> record-prices -> gate, with the searches dir redirected to tmp."""
    monkeypatch.setattr(vacation, "SEARCHES_DIR", tmp_path)

    form_path = tmp_path / "form.json"
    form_path.write_text(json.dumps(base_form(tourism_scope="domestic", total_budget=1200)))

    res, code = vacation.cmd_prescreen(type("A", (), {"form": str(form_path)}))
    assert code == 0
    state_file = res["state_file"]
    ids = [c["id"] for c in res["candidates"]]

    # Hand-write plausible prices: one clearly viable, one clearly over budget.
    prices = [
        {"id": ids[0], "transport": {"mode": "train", "carrier": "OUIGO",
            "rt_per_person": 40, "is_round_trip": True,
            "outbound": {"depart": "08:00", "arrive": "10:00", "ref": "OUIGO 1"},
            "inbound": {"depart": "18:00", "arrive": "20:00", "ref": "OUIGO 2"}},
         "lodging": {"name": "Hotel A", "nightly": 80, "stars": 3},
         "deals": ["promo"], "source_urls": ["http://x"]},
        {"id": ids[1], "transport": {"carrier": "TGV", "rt_per_person": 90, "is_round_trip": True},
         "lodging": {"name": "Hotel B", "nightly": 300, "stars": 5}},
    ]
    res2, code2 = vacation.cmd_record_prices(
        type("A", (), {"search": state_file, "json": json.dumps(prices)}))
    assert code2 == 0
    assert ids[0] in res2["recorded"]

    res3, code3 = vacation.cmd_gate(type("A", (), {"search": state_file}))
    assert code3 == 0
    assert res3["status"] in ("viable", "stretch_only", "budget_too_low")
    assert res3["viable_count"] >= 1
    output = json.loads(Path(res3["output_file"]).read_text(encoding="utf-8"))
    assert output["viable_plans"][0]["rank"] == 1
    # the 300/night hotel must NOT be in the viable list
    assert all(p["id"] != ids[1] for p in output["viable_plans"])
