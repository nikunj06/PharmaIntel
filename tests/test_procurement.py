from datetime import date, timedelta

from src.procurement import optimise

TODAY = date(2026, 1, 1)


def item(**kw):
    base = {"name": "A", "lead": 1, "pack": 10, "min_packs": 1, "cost": 100,
            "price": 130, "essential": 0, "rate": 20.0, "sigma": 4.0,
            "pending": 0, "batches": []}
    return base | kw


def units(plan):
    return sum(p["units"] for p in plan)


def test_zero_budget_reports_unmet():
    plan = optimise([item()], 0, TODAY)
    assert units(plan) == 0 and plan[0]["unmet_units"] > 0


def test_budget_packs_and_no_wasteful_spend():
    assert units(optimise([item()], 2500, TODAY)) == 20
    rich = units(optimise([item()], 10**9, TODAY))
    assert 20 <= rich <= 40 and rich % 10 == 0


def test_pending_orders_prevent_reordering():
    assert optimise([item(pending=500)], 10**9, TODAY) == []


def test_expiring_stock_is_not_fully_counted():
    stock = {"batch_id": 1, "qty": 500, "cost": 100}
    fresh = {**stock, "expiry": TODAY + timedelta(100)}
    assert optimise([item(batches=[fresh])], 10**9, TODAY) == []
    # Only 20 of 500 can sell before expiry, so cover must be topped up.
    old = {**stock, "expiry": TODAY + timedelta(1)}
    plan = optimise([item(batches=[old])], 10**9, TODAY)
    assert plan[0]["expiring_unsold"] == 480 and units(plan) > 0


def test_essential_comes_first_and_shortfall_is_reported():
    items = [item(), item(name="E", rate=0.1, sigma=0.3, essential=30)]
    plan = {p["product"]: p for p in optimise(items, 2000, TODAY)}
    assert plan["E"]["units"] == 20 and plan["E"]["essential_shortfall"] == 10


def test_minimum_order():
    assert units(optimise([item(min_packs=5)], 4000, TODAY)) == 0
