"""Run one policy from the shared end-of-history state."""
import copy
from datetime import date, timedelta

import numpy as np
import pandas as pd

from src.data_generator import shelf_life
from src.inventory import fefo


def simulate(start, demand, policy, cap, seed, extra_lead=0, shelf_divisor=1):
    """start: products, leads, batches, pending, raw. demand: days x products."""
    batches = copy.deepcopy(start["batches"])
    pending = copy.deepcopy(start["pending"])
    raw = start["raw"].copy()
    sales = {pid: raw[pid].fillna(0).tolist() for pid in raw.columns}
    next_id = 1 + max((b["batch_id"] for bs in batches.values() for b in bs), default=0)
    daily, orders_log = [], []
    for stamp, wanted_today in demand.iterrows():
        day = stamp.date()
        row = dict.fromkeys(["demand", "sold", "essential_demand", "essential_sold",
                             "stockouts", "demand_days", "revenue", "cogs",
                             "expired", "received", "ordered"], 0)
        state, observed = {}, {}
        for pid, product in start["products"].items():
            stock = batches[pid]
            for order in [o for o in pending[pid] if o["due"] <= day]:
                life = max(2, shelf_life(pid, day, seed) // shelf_divisor)
                stock.append({"batch_id": next_id, "qty": order["qty"], "cost": product[5],
                              "expiry": day + timedelta(days=life)})
                next_id += 1
                row["received"] += order["qty"] * product[5]
                pending[pid].remove(order)
            row["expired"] += sum(b["qty"] * b["cost"] for b in stock if b["expiry"] < day)
            stock[:] = [b for b in stock if b["expiry"] >= day]

            wanted = int(wanted_today[pid])
            used = fefo(stock, wanted, day)
            sold = sum(q for _, q, _ in used)
            stock[:] = [b for b in stock if b["qty"]]
            row["demand"] += wanted
            row["sold"] += sold
            if product[8]:
                row["essential_demand"] += wanted
                row["essential_sold"] += sold
            row["demand_days"] += wanted > 0
            row["stockouts"] += wanted > sold
            row["revenue"] += sold * product[4]
            row["cogs"] += sum(q * c for _, q, c in used)
            sales[pid].append(sold)
            observed[pid] = np.nan if wanted > sold else sold

            # Stock expiring today cannot serve any later day, for every policy.
            on_hand = sum(b["qty"] for b in stock if b["expiry"] > day)
            incoming = sum(o["qty"] for o in pending[pid])
            state[pid] = {
                "product": product, "lead": start["leads"][pid] + extra_lead,
                "batches": [b for b in stock if b["expiry"] > day],
                "stock": on_hand, "pending": incoming, "sales": sales[pid],
                "orders": [(o["due"], o["qty"]) for o in pending[pid]],
                "position": on_hand + incoming, "fallback": 0.0,
                "rate": float(np.mean(sales[pid][-30:]))}
        raw.loc[stamp] = pd.Series(observed)

        decisions = policy(state, raw, cap, day)
        for pid, qty in decisions.items():
            row["ordered"] += qty * start["products"][pid][5]
            pending[pid].append({"due": day + timedelta(days=state[pid]["lead"]), "qty": qty})
            orders_log.append((day, pid, qty))
        row["inventory"] = sum(b["qty"] * b["cost"] for bs in batches.values() for b in bs)
        daily.append({"date": day, **row})
    outstanding = sum(o["qty"] * start["products"][pid][5]
                      for pid, os in pending.items() for o in os)
    return pd.DataFrame(daily), outstanding, orders_log
