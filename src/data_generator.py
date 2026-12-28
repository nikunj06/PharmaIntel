"""Synthetic pharmacy history. Every figure is an assumption, not market data.

Demand and shelf life use keyed random streams, so they never depend on the
order in which a purchasing policy happens to act.
"""
import math
from datetime import date, timedelta

import numpy as np

from src.inventory import fefo

EVAL_START = date(2026, 1, 1)
PATTERNS = ["fast", "slow", "seasonal", "intermittent", "trend", "shock"]
CATEGORIES = ["Analgesics", "Antibiotics", "Antihistamines", "Gastrointestinal",
              "Vitamins", "Dermatology", "Chronic care", "Respiratory",
              "Diabetes", "General OTC"]


def make_masters(n, n_suppliers, lead_range, seed):
    rng = np.random.default_rng([seed, 0])
    suppliers = [(s, f"Supplier {s}", int(rng.integers(lead_range[0], lead_range[1] + 1)))
                 for s in range(1, n_suppliers + 1)]
    products = []
    for p in range(1, n + 1):
        cost = int(rng.integers(50, 3000))
        pack = int(rng.choice([1, 10, 15, 30]))
        essential = pack * 2 if rng.random() < 0.15 else 0
        products.append((p, f"SYN-{p:04d}", CATEGORIES[(p - 1) % 10], "unit",
                         round(cost * rng.uniform(1.15, 1.4)), cost, pack, 1,
                         essential, int(rng.integers(1, n_suppliers + 1))))
    return suppliers, products


def make_demand(pid, days, seed):
    rng = np.random.default_rng([seed, 1, pid])
    pattern = PATTERNS[(pid - 1) % len(PATTERNS)]
    t = np.arange(days)
    base = rng.uniform(8, 25) if pattern == "fast" else rng.uniform(1, 8)
    if pattern == "slow":
        base = rng.uniform(0.1, 1)
    mean = np.full(days, base)
    if pattern == "seasonal":
        mean *= 1 + 0.6 * np.sin(2 * np.pi * t / 365 + rng.uniform(0, 6.28))
    elif pattern == "trend":
        mean *= np.linspace(0.7, 1.4, days)
    elif pattern == "shock":
        start = int(rng.integers(0, max(1, days - 14)))
        mean[start:start + 14] *= 3
    demand = rng.poisson(mean * rng.gamma(5, 1 / 5, days))
    if pattern == "intermittent":
        demand *= rng.random(days) < 0.2
    return demand.astype(int)


def shelf_life(pid, day, seed):
    """Days from receipt to expiry: 10% of receipts are short-dated."""
    rng = np.random.default_rng([seed, 2, pid, day.toordinal()])
    low, high = (20, 61) if rng.random() < 0.10 else (90, 541)
    return int(rng.integers(low, high))


def baseline_order(sales, opening_rate, stock, pending, lead, product):
    """Min-max policy using observed sales only."""
    pack, essential = product[6], product[8]
    recent = sales[-28:]
    rate = float(np.mean(recent)) if recent else opening_rate
    std = float(np.std(recent)) if len(recent) > 1 else math.sqrt(rate)
    reorder = rate * lead + max(essential, 1.65 * std * math.sqrt(lead))
    position = stock + pending
    if position > reorder:
        return 0
    packs = math.ceil((reorder + 7 * rate - position) / pack)
    return max(product[7], packs) * pack if packs > 0 else 0


def generate(n_products, history_days, eval_days, n_suppliers, lead_range, seed):
    suppliers, products = make_masters(n_products, n_suppliers, lead_range, seed)
    leads = {s[0]: s[2] for s in suppliers}
    start = EVAL_START - timedelta(days=history_days)
    demand = {p[0]: make_demand(p[0], history_days + eval_days, seed) for p in products}
    orders, batches, moves, sales = [], [], [], []

    for p in products:
        pid, price, cost, pack, sid = p[0], p[4], p[5], p[6], p[9]
        lead = leads[sid]
        stock, observed, pending = [], [], []

        def receive(day, qty, order_id, kind):
            bid = len(batches) + 1
            expiry = day + timedelta(days=shelf_life(pid, day, seed))
            batches.append((bid, pid, order_id, day.isoformat(),
                            expiry.isoformat(), qty, cost))
            moves.append((bid, day.isoformat(), kind, qty))
            stock.append({"batch_id": bid, "expiry": expiry, "qty": qty, "cost": cost})

        # Scenario set-up only: opening stock is about two weeks of demand.
        opening = math.ceil(max(1.0, demand[pid][:14].sum()) / pack) * pack
        receive(start, opening, None, "Opening")

        for i in range(history_days):
            day = start + timedelta(days=i)
            for order in [o for o in pending if o["due"] == day]:
                orders[order["id"] - 1][5:6] = [day.isoformat()]
                orders[order["id"] - 1][8] = "Received"
                receive(day, order["qty"], order["id"], "Purchase")
                pending.remove(order)
            for b in stock:
                if b["expiry"] < day and b["qty"]:
                    moves.append((b["batch_id"], day.isoformat(), "Expiry", -b["qty"]))
                    b["qty"] = 0

            wanted = int(demand[pid][i])
            used = fefo(stock, wanted, day)
            sold = sum(q for _, q, _ in used)
            for bid, qty, _ in used:
                moves.append((bid, day.isoformat(), "Sale", -qty))
            sales.append((day.isoformat(), pid, sold, sold * price,
                          sum(q * c for _, q, c in used), int(wanted > sold)))
            observed.append(sold)
            stock = [b for b in stock if b["qty"]]

            qty = baseline_order(observed, opening / 14, sum(b["qty"] for b in stock if b["expiry"] > day),
                                 sum(o["qty"] for o in pending), lead, p)
            if qty:
                oid = len(orders) + 1
                due = day + timedelta(days=lead)
                orders.append([oid, pid, sid, day.isoformat(), due.isoformat(),
                               None, qty, cost, "Pending"])
                pending.append({"id": oid, "due": due, "qty": qty})

    spend = sum(o[6] * o[7] for o in orders)
    return {
        "suppliers": suppliers, "products": products, "purchase_orders": orders,
        "batches": batches,
        "inventory_movements": [(i + 1, *m) for i, m in enumerate(moves)],
        "daily_sales": sales,
        "simulation_demand": [((start + timedelta(days=i)).isoformat(), pid, int(q))
                              for pid, series in demand.items()
                              for i, q in enumerate(series)],
        "mean_daily_spend_paise": round(spend / history_days),
    }
