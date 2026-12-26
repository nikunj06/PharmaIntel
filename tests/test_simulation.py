from datetime import date, timedelta

import pandas as pd

from src.metrics import summarise
from src.policies import average_demand, min_stock
from src.simulation import simulate

DAYS = pd.date_range("2026-01-01", periods=10)


def start():
    history = pd.DataFrame({1: [5.0] * 40}, index=pd.date_range("2025-11-22", periods=40))
    return {
        "products": {1: (1, "P", "C", "unit", 130, 100, 10, 1, 0, 1)},
        "leads": {1: 2},
        "batches": {1: [{"batch_id": 1, "qty": 20, "cost": 100,
                         "expiry": date(2026, 6, 1)}]},
        "pending": {1: [{"due": date(2026, 1, 2), "qty": 10}]},
        "raw": history,
    }


def demand(values):
    return pd.DataFrame({1: values}, index=DAYS)


def test_reconciles_respects_cap_and_leaves_start_untouched():
    for policy in (min_stock, average_demand):
        s = start()
        daily, outstanding, _ = simulate(s, demand([5] * 10), policy, 2000, 1)
        closing = 20 * 100 + daily["received"].sum() - daily["cogs"].sum()
        assert daily["inventory"].iloc[-1] == closing - daily["expired"].sum()
        assert summarise(daily, outstanding, 2000)["cap_breaches"] == 0
        assert s["batches"][1][0]["qty"] == 20 and len(s["pending"][1]) == 1


def test_delivery_arrives_on_due_date():
    daily, _, _ = simulate(start(), demand([0] * 10), lambda *a: {}, 0, 1)
    assert list(daily["received"][:3]) == [0, 1000, 0]


def test_policy_cannot_see_future_demand():
    calm = simulate(start(), demand([5] * 10), average_demand, 10**9, 1)[2]
    spike = simulate(start(), demand([5] * 5 + [50] * 5), average_demand, 10**9, 1)[2]
    cut = date(2026, 1, 1) + timedelta(5)
    assert [o for o in calm if o[0] < cut] == [o for o in spike if o[0] < cut]
