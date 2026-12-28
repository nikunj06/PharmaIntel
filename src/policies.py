"""Purchasing policies. Each sees only its own observed state."""
import math

import numpy as np

from src.data_generator import baseline_order
from src.forecasting import latest_forecast, repair
from src.procurement import optimise


def allocate(requests, state, cap):
    """Shared budget rule for baselines: essential shortfalls, then lowest cover."""
    def urgency(pid):
        s = state[pid]
        floor = s["product"][8]
        safe = not floor or s["position"] >= floor + s["rate"] * s["lead"]
        return (safe, s["position"] / max(s["rate"], 0.01), pid)

    orders = {}
    for pid in sorted(requests, key=urgency):
        product = state[pid]["product"]
        pack, cost = product[6], product[5]
        packs = min(requests[pid] // pack, cap // (pack * cost))
        if packs >= product[7]:
            orders[pid] = packs * pack
            cap -= packs * pack * cost
    return orders


def min_stock(state, raw, cap, as_of):
    """Strategy A: min-max with about a week's lot."""
    requests = {pid: baseline_order(s["sales"], s["fallback"], s["stock"],
                                    s["pending"], s["lead"], s["product"])
                for pid, s in state.items()}
    return allocate({p: q for p, q in requests.items() if q}, state, cap)


def average_demand(state, raw, cap, as_of):
    """Strategy B: daily order-up-to from the 30-day average plus safety stock."""
    requests = {}
    for pid, s in state.items():
        recent, lead = s["sales"][-30:], s["lead"]
        # Same essential rule as the optimiser: floor left after L days' demand.
        buffer = max(s["product"][8], 1.65 * np.std(recent) * math.sqrt(lead))
        target = np.mean(recent) * lead + buffer
        pack = s["product"][6]
        packs = math.ceil((target - s["position"]) / pack)
        if packs > 0:
            requests[pid] = max(packs, s["product"][7]) * pack
    return allocate(requests, state, cap)


def pharmaintel(models, holding_rate, shelf_days):
    """Strategy C: forecast chosen on history, then the MILP."""
    def decide(state, raw, cap, as_of):
        rates = {h: latest_forecast(raw, h, best) for h, (best, _) in models.items()}
        items = []
        for pid, s in state.items():
            p, lead = s["product"], s["lead"]
            items.append({
                "name": pid, "lead": lead, "pack": p[6], "min_packs": p[7],
                "cost": p[5], "price": p[4], "essential": p[8],
                "rate": float(rates[lead][pid]), "sigma": float(models[lead][1][pid]),
                "pending": s["orders"], "batches": s["batches"]})
        plan = optimise(items, cap, as_of, holding_rate, shelf_days)
        return {row["product"]: row["units"] for row in plan if row["units"]}
    return decide
