"""One test per confirmed audit bug."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from src.forecasting import cumulative_sigma
from src.metrics import meets_target, summarise
from src.procurement import assess, optimise
from src.simulation import simulate

TODAY = date(2026, 1, 1)


def item(**kw):
    return {"name": "A", "lead": 1, "pack": 10, "min_packs": 1, "cost": 100,
            "price": 130, "essential": 0, "rate": 20.0, "sigma": 4.0,
            "pending": [], "batches": []} | kw


@pytest.mark.parametrize("h", [1, 2, 3])
def test_sigma_scales_with_horizon(h):
    daily = pd.DataFrame(np.random.default_rng(0).normal(0, 2, (20000, h)))
    assert cumulative_sigma(daily.mean(axis=1), h) == pytest.approx(daily.sum(axis=1).std())


def test_minimum_order_covers_essential_need():
    row = optimise([item(rate=0.0, sigma=0.0, essential=10, min_packs=3)], 10**9, TODAY)[0]
    assert row["packs"] == 3 and row["essential_shortfall"] == 0 and row["unmet_units"] == 0


def test_high_volume_is_not_truncated():
    values = assess(item(pack=1, rate=500.0, sigma=20.0), TODAY, 0.2, 90)["values"]
    assert len(values) > 500


def test_empty_portfolio():
    assert optimise([], 1000, TODAY) == []


def test_both_stages_report_status():
    row = optimise([item()], 10**9, TODAY)[0]
    assert {row["stage1_essential"], row["stage2_value"]} <= {"optimal", "within_gap"}


def test_stock_expiring_today_is_not_available_tomorrow():
    seen = []
    start = {
        "products": {1: (1, "P", "C", "unit", 130, 100, 10, 1, 0, 1)},
        "leads": {1: 1}, "pending": {1: []},
        "batches": {1: [{"batch_id": 1, "qty": 20, "cost": 100, "expiry": TODAY}]},
        "raw": pd.DataFrame({1: [1.0]}, index=pd.DatetimeIndex(["2025-12-31"])),
    }

    def policy(state, *args):
        seen.append((state[1]["stock"], state[1]["position"]))
        return {}

    simulate(start, pd.DataFrame({1: [0]}, index=pd.DatetimeIndex([TODAY])), policy, 0, 1)
    assert seen == [(0, 0)]


def test_undefined_ratios_are_unavailable():
    columns = ["demand", "sold", "essential_demand", "essential_sold", "stockouts",
               "demand_days", "revenue", "cogs", "expired", "received", "ordered",
               "inventory"]
    daily = pd.DataFrame([{"date": TODAY} | dict.fromkeys(columns, 0)])
    result = summarise(daily, 0, 0)
    assert result["fill_rate_pct"] is None and result["turnover_in_period"] is None
    assert meets_target(result, result, 0.5) is None
