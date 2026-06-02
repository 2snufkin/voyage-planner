"""Unit tests for the pure budget-gate math (no I/O)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vacation import classify, compute_costs  # noqa: E402


def test_gate_passes_when_under_budget():
    # train 38/pp RT x2 = 76 ; lodging 78 x7 = 546 ; subtotal 622 ; buffer 10% of 1500 = 150
    b = compute_costs(38.0, True, 78.0, 7, 2, 1500, 10)
    assert b["transport_total"] == 76.0
    assert b["lodging_total"] == 546.0
    assert b["subtotal"] == 622.0
    assert b["buffer"] == 150.0
    assert b["grand_total"] == 772.0
    assert b["gate"] == "PASS"
    assert b["remaining"] == 728.0


def test_gate_fails_when_over_budget():
    # flights 600/pp RT x2 = 1200 ; lodging 250 x7 = 1750 ; subtotal 2950 ; buffer 150
    b = compute_costs(600.0, True, 250.0, 7, 2, 1500, 10)
    assert b["gate"] == "FAIL"
    assert b["grand_total"] == 3100.0
    assert b["shortfall"] == 1600.0


def test_remaining_never_negative_on_fail():
    b = compute_costs(600.0, True, 250.0, 7, 2, 1500, 10)
    assert b["remaining"] == 0.0


def test_shortfall_zero_on_pass():
    b = compute_costs(38.0, True, 78.0, 7, 2, 1500, 10)
    assert b["shortfall"] == 0.0


def test_one_way_flight_is_doubled():
    rt = compute_costs(200.0, True, 80.0, 5, 2, 3000, 0)
    ow = compute_costs(200.0, False, 80.0, 5, 2, 3000, 0)
    assert ow["transport_total"] == rt["transport_total"] * 2


def test_zero_buffer():
    b = compute_costs(100.0, True, 90.0, 7, 2, 3000, 0)
    assert b["buffer"] == 0.0
    assert b["grand_total"] == b["subtotal"]


def test_buffer_clamped_to_50():
    b = compute_costs(100.0, True, 90.0, 7, 2, 3000, 999)
    # buffer capped at 50% -> 1500
    assert b["buffer"] == 1500.0


def test_single_adult_group():
    b = compute_costs(120.0, True, 90.0, 5, 1, 2000, 10)
    assert b["transport_total"] == 120.0  # x1, not x2


def test_children_count_toward_transport():
    b = compute_costs(100.0, True, 90.0, 5, 3, 5000, 0)  # 2 adults + 1 child
    assert b["transport_total"] == 300.0


def test_lodging_not_multiplied_by_group():
    a = compute_costs(0.0, True, 100.0, 4, 2, 5000, 0)
    b = compute_costs(0.0, True, 100.0, 4, 5, 5000, 0)
    assert a["lodging_total"] == b["lodging_total"] == 400.0


def test_minimum_budget_needed_formula():
    b = compute_costs(600.0, True, 250.0, 7, 2, 1500, 10)
    # subtotal 2950 * 1.10 = 3245
    assert b["minimum_budget_needed"] == 3245.0


def test_utilization_rounded_one_decimal():
    b = compute_costs(38.0, True, 78.0, 7, 2, 1500, 10)
    assert b["utilization_pct"] == round(772.0 / 1500 * 100, 1)


def test_classify_viable_stretch_over():
    budget = 1500
    viable = compute_costs(38.0, True, 78.0, 7, 2, budget, 10)
    assert classify(viable, budget) == "viable"

    # shortfall exactly 25% (375) -> stretch. Build it: subtotal+buffer = 1875
    # buffer 0 for simplicity ; lodging 0 ; transport 1875 via 937.5/pp x2
    stretch = compute_costs(937.5, True, 0.0, 7, 2, budget, 0)
    assert stretch["shortfall"] == 375.0
    assert classify(stretch, budget) == "stretch"

    over = compute_costs(2000.0, True, 0.0, 7, 2, budget, 0)
    assert classify(over, budget) == "over"


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        compute_costs(100, True, 80, 0, 2, 1500, 10)   # nights < 1
    with pytest.raises(ValueError):
        compute_costs(100, True, 80, 7, 0, 1500, 10)   # group < 1
    with pytest.raises(ValueError):
        compute_costs(100, True, 80, 7, 2, 0, 10)      # budget <= 0
