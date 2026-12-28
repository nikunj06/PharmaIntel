"""Two-stage pack-level MILP.

Order placed at end of day t arrives at start of t+L and must cover t+1..t+L.
Essential stock must remain at the end of day t+L. A pack's value is expected margin saved minus carrying and expiry cost.
"""
import math
from datetime import timedelta

import pulp
from scipy.stats import nbinom, poisson

from src.inventory import project_position

MAX_PACKS = 100_000  # guard against absurd inputs; never truncates silently


class SolverError(RuntimeError):
    """The solver gave no usable or no valid solution."""


def sell_probability(k, mean, sigma):
    """P(protection-period demand >= k)."""
    if mean <= 0:
        return 0.0
    var = sigma ** 2
    if var > mean * 1.01:
        return float(nbinom.sf(k - 1, mean ** 2 / (var - mean), mean / var))
    return float(poisson.sf(k - 1, mean))


def assess(item, as_of, holding_rate, shelf_days):
    """Stock position and the value of each successive pack."""
    lead, rate, pack = item["lead"], item["rate"], item["pack"]
    projected = project_position(item["batches"], item["pending"], rate, lead,
                                 as_of, shelf_days)
    position = projected["position"]
    # Essential minimum: still on the shelf at the END of day t+L.
    gap = 0
    if item["essential"]:
        short_by = item["essential"] + projected["day_l_need"] - projected["lasting"]
        gap = max(0, math.ceil(short_by - 1e-9))
    margin = item["price"] - item["cost"]
    values = []
    while True:
        first = math.floor(position) + len(values) * pack + 1
        value = 0.0
        for k in range(first, first + pack):
            p = sell_probability(k, rate * lead, item["sigma"])
            days_held = k / rate if rate > 0 else shelf_days
            value += p * margin
            value -= (1 - p) * item["cost"] * holding_rate * days_held / 365
            if k > rate * shelf_days:
                value -= item["cost"]
        count = len(values)
        needed = count * pack < gap
        # A worthwhile or essential order must be able to reach the minimum.
        filling_minimum = 0 < count < item["min_packs"]
        if value <= 0 and not needed and not filling_minimum:
            break
        if count >= MAX_PACKS:
            raise SolverError(f"{item['name']}: more than {MAX_PACKS} candidate packs")
        values.append(value)
    horizon = as_of + timedelta(days=lead)
    return {**item, "on_hand": sum(b["qty"] for b in item["batches"]),
            "incoming": sum(q for due, q in item["pending"] if due <= horizon),
            "expiring": round(projected["expiring_unsold"]),
            "lost_before": round(projected["lost_before_arrival"], 1),
            "position": round(position), "gap": gap, "values": values}


def _solve(prob):
    """Return "optimal" or "within_gap"; anything else is an error."""
    try:
        # CBC preprocessing crashed on a tight-budget model, so it is off.
        stats = prob.solve(pulp.COIN_CMD(msg=False, timeLimit=60,
                                         options=["preprocess off"]))
    except pulp.PulpSolverError as error:
        raise SolverError(f"solver failed: {error}") from error
    labels = {pulp.LpSolveStatus.Optimal: "optimal",
              pulp.LpSolveStatus.GapLimit: "within_gap"}
    if stats.status not in labels or not stats.has_solution:
        raise SolverError(f"no usable solution: {stats.status}")
    return labels[stats.status]


def unconstrained_packs(row):
    """Packs that would be bought with no budget limit."""
    needed = math.ceil(row["gap"] / row["pack"])
    if not row["values"]:
        return 0
    lowest = max(needed, row["min_packs"])
    options = [] if needed else [(0.0, 0)]
    total = sum(row["values"][:lowest - 1])
    for n in range(lowest, len(row["values"]) + 1):
        total += row["values"][n - 1]
        options.append((total, n))
    return max(options, key=lambda o: (o[0], -o[1]))[1]


def optimise(items, budget, as_of, holding_rate=0.20, shelf_days=90):
    if not items:
        return []
    rows = [assess(i, as_of, holding_rate, shelf_days) for i in items]
    prob = pulp.LpProblem("procurement", pulp.LpMinimize)
    buy, short, spend = {}, {}, []
    for n, r in enumerate(rows):
        packs = [prob.add_variable(f"y_{n}_{j}", 0, 1, cat="Integer")
                 for j in range(len(r["values"]))]
        buy[n] = packs
        if packs:
            used = prob.add_variable(f"use_{n}", 0, 1, cat="Integer")
            prob += pulp.lpSum(packs) >= r["min_packs"] * used
            prob += pulp.lpSum(packs) <= len(packs) * used
        short[n] = prob.add_variable(f"s_{n}", 0)
        prob += pulp.lpSum(packs) * r["pack"] + short[n] >= r["gap"]
        spend += [r["pack"] * r["cost"] * y for y in packs]
    prob += pulp.lpSum(spend + [0 * short[0]]) <= budget

    # Stage 1: smallest essential shortfall. Stage 2: best value without worsening it.
    shortfall = pulp.lpSum(short.values())
    prob.setObjective(shortfall)
    stage1 = _solve(prob)
    best_short = sum(s.value() for s in short.values())
    prob += shortfall <= best_short + 1e-6
    prob.setObjective(pulp.lpSum(
        -value * y for n, r in enumerate(rows) for value, y in zip(r["values"], buy[n])))
    stage2 = _solve(prob)

    plan = []
    for n, r in enumerate(rows):
        count = sum(round(y.value()) for y in buy[n])
        units = count * r["pack"]
        wanted = unconstrained_packs(r)
        if not wanted and not count and not r["gap"]:
            continue
        plan.append({
            "product": r["name"], "stock": r["on_hand"], "incoming": r["incoming"],
            "expiring_unsold": r["expiring"],
            "lost_before_arrival": r["lost_before"],
            "forecast_demand": round(r["rate"] * r["lead"], 1),
            "packs": count, "units": units, "cost_paise": units * r["cost"],
            "unmet_units": max(0, wanted * r["pack"] - units),
            "essential_shortfall": max(0, r["gap"] - units),
            "stage1_essential": stage1, "stage2_value": stage2,
            "priority": "Essential" if r["gap"] else "Standard",
            "reason": (f"Position {r['position']} units against {r['rate'] * r['lead']:.1f} "
                       f"expected over {r['lead']} day(s); essential minimum {r['essential']}."),
        })
    validate(plan, rows, budget, best_short)
    return plan


def validate(plan, rows, budget, best_short):
    """Independent check of the returned plan."""
    def check(ok, message):
        if not ok:
            raise SolverError(f"invalid plan: {message}")

    by_name = {r["name"]: r for r in rows}
    check(sum(p["cost_paise"] for p in plan) <= budget, "budget exceeded")
    for p in plan:
        r = by_name[p["product"]]
        check(p["packs"] >= 0 and p["units"] == p["packs"] * r["pack"], "pack size")
        check(p["cost_paise"] == p["units"] * r["cost"], "cost")
        check(p["packs"] == 0 or p["packs"] >= r["min_packs"], "below minimum order")
        check(p["essential_shortfall"] == max(0, r["gap"] - p["units"]), "shortfall")
    total = sum(p["essential_shortfall"] for p in plan)
    check(total <= best_short + 1e-3, "essential shortfall worsened")
