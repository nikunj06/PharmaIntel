"""Timing conventions for lead times of 1, 2 and 3 days."""
from datetime import date, timedelta

import pandas as pd
import pytest

from src.inventory import project_position
from src.policies import average_demand, min_stock, pharmaintel
from src.procurement import optimise
from src.simulation import simulate

T = date(2026, 1, 1)
FAR = T + timedelta(100)


def batch(qty):
    return {"batch_id": 1, "qty": qty, "cost": 100, "expiry": FAR}


@pytest.mark.parametrize("lead", [1, 2, 3])
def test_projection_covers_exactly_l_days(lead):
    p = project_position([batch(5 * lead)], [], 5, lead, T, 90)
    assert p["position"] == 5 * lead and p["lasting"] == 5
    assert p["lost_before_arrival"] == 0


@pytest.mark.parametrize("lead", [1, 2, 3])
def test_late_delivery_cannot_prevent_shortage(lead):
    late = [(T + timedelta(lead + 1), 100)]
    p = project_position([], late, 5, lead, T, 90)
    assert p["lasting"] == 0 and p["lost_before_arrival"] == 5 * (lead - 1)


def test_pending_order_arriving_after_stockout():
    p = project_position([batch(5)], [(T + timedelta(3), 20)], 5, 3, T, 90)
    assert p["lost_before_arrival"] == 5 and p["lasting"] == 20


def test_essential_shortfall_reported_at_end_of_day():
    item = {"name": "E", "lead": 1, "pack": 10, "min_packs": 1, "cost": 100,
            "price": 130, "essential": 20, "rate": 5.0, "sigma": 0.0,
            "pending": [], "batches": [batch(20)]}
    row = optimise([item], 0, T)[0]
    assert row["essential_shortfall"] == 5


@pytest.mark.parametrize("lead", [1, 2, 3])
@pytest.mark.parametrize("name", ["min", "average", "optimiser"])
def test_every_policy_keeps_the_minimum_under_steady_demand(name, lead):
    policy = {"min": min_stock, "average": average_demand,
              "optimiser": pharmaintel({lead: ("ma30", pd.Series({1: 0.0}))}, 0.2, 90)}[name]
    history = pd.date_range("2025-11-22", periods=40)
    start = {
        "products": {1: (1, "P", "C", "unit", 130, 100, 1, 1, 10, 1)},
        "leads": {1: lead}, "pending": {1: []},
        "batches": {1: [batch(5 * lead + 10)]},
        "raw": pd.DataFrame({1: [5.0] * 40}, index=history),
    }
    days = pd.date_range("2026-01-01", periods=10)
    run, _, _ = simulate(start, pd.DataFrame({1: [5] * 10}, index=days), policy, 10**9, 1)
    assert run["sold"].sum() == 50 and (run["inventory"] >= 10 * 100).all()
