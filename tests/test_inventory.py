from datetime import date, timedelta

import pandas as pd

from src.data_generator import generate
from src.inventory import abc_classes, fefo, project_expiry

TODAY = date(2026, 1, 1)


def batch(bid, qty, days):
    return {"batch_id": bid, "qty": qty, "cost": 100, "expiry": TODAY + timedelta(days)}


def test_fefo_example():
    stock = [batch(3, 100, 30), batch(1, 40, 10), batch(2, 60, 20)]
    assert fefo(stock, 65, TODAY) == [(1, 40, 100), (2, 25, 100)]
    assert [b["qty"] for b in stock] == [100, 0, 35]


def test_fefo_skips_expired_and_allows_partial():
    stock = [batch(1, 10, -1), batch(2, 5, 0)]
    assert fefo(stock, 20, TODAY) == [(2, 5, 100)]


def test_projection_does_not_reuse_demand():
    stock = [batch(1, 40, 10), batch(2, 60, 20)]
    assert project_expiry(stock, 3, TODAY) == {1: 10, 2: 30}
    assert project_expiry(stock, 0, TODAY) == {1: 40, 2: 60}


def test_abc():
    result = abc_classes(pd.Series({1: 80, 2: 15, 3: 5}))
    assert result.to_dict() == {1: "A", 2: "B", 3: "C"}


def test_generated_history_reconciles_and_reproduces():
    args = (12, 60, 10, 3, (1, 3), 42)
    data = generate(*args)
    assert data == generate(*args)
    balance, sold = {}, 0
    for _, bid, _, kind, change in data["inventory_movements"]:
        balance[bid] = balance.get(bid, 0) + change
        assert balance[bid] >= 0
        sold -= change if kind == "Sale" else 0
    assert sold == sum(row[2] for row in data["daily_sales"])
    demand = {(d, p): q for d, p, q in data["simulation_demand"]}
    assert all(row[2] <= demand[row[0], row[1]] for row in data["daily_sales"])


