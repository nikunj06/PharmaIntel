"""Usage: python -m scripts.run_evaluation [scenario ...]"""
import json
import sys
import time
from datetime import date

import pandas as pd

import config
from src.database import connect
from src.forecasting import evaluate, sales_matrix
from src.metrics import meets_target, summarise
from src.policies import average_demand, min_stock, pharmaintel
from src.simulation import simulate

meta = json.loads((config.DATA_DIR / "scenario.json").read_text())
with connect(config.DB_PATH) as conn:
    raw = sales_matrix(conn)
    products = {r[0]: r for r in conn.execute("SELECT * FROM products")}
    leads = dict(conn.execute("SELECT p.product_id, s.lead_time_days FROM products p "
                              "JOIN suppliers s USING (supplier_id)"))
    batches = {p: [] for p in products}
    for bid, pid, expiry, cost, qty in conn.execute(
            """SELECT b.batch_id, b.product_id, b.expiry_date, b.unit_cost_paise,
                      SUM(m.quantity_change) FROM batches b
               JOIN inventory_movements m USING (batch_id)
               GROUP BY b.batch_id HAVING SUM(m.quantity_change) > 0"""):
        batches[pid].append({"batch_id": bid, "qty": qty, "cost": cost,
                             "expiry": date.fromisoformat(expiry)})
    pending = {p: [] for p in products}
    for pid, due, qty in conn.execute(
            "SELECT product_id, expected_arrival_date, ordered_quantity "
            "FROM purchase_orders WHERE status = 'Pending'"):
        pending[pid].append({"due": date.fromisoformat(due), "qty": qty})

# Only the simulator reads latent demand.
with connect(config.SIM_DB_PATH) as conn:
    demand = pd.read_sql("SELECT * FROM simulation_demand", conn).pivot(
        index="demand_date", columns="product_id", values="actual_demand")
demand.index = pd.to_datetime(demand.index)
demand = demand[demand.index > raw.index[-1]].head(config.MODES[meta["mode"]]["eval_days"])

start = {"products": products, "leads": leads, "batches": batches,
         "pending": pending, "raw": raw}
rows, series = [], []
for name in sys.argv[1:] or config.SCENARIOS:
    s = config.SCENARIOS[name]
    cap = round(meta["daily_cap_paise"] * s.get("budget", 1))
    extra = s.get("extra_lead", 0)
    models = {}
    for h in {v + extra for v in leads.values()}:
        _, best, sigma = evaluate(raw, h)  # history only
        models[h] = (best, sigma)
    policies = {"A_min_stock": min_stock, "B_average": average_demand,
                "C_pharmaintel": pharmaintel(models, config.HOLDING_RATE_ANNUAL,
                                             config.ASSUMED_SHELF_DAYS)}
    results = {}
    for label, policy in policies.items():
        began = time.perf_counter()
        daily, outstanding, _ = simulate(start, demand, policy, cap, meta["seed"],
                                         extra, s.get("shelf_divisor", 1))
        results[label] = summarise(daily, outstanding, cap)
        rows.append({"scenario": name, "strategy": label, **results[label]})
        series.append(daily.assign(scenario=name, strategy=label))
        print(f"{name:15} {label:14} {time.perf_counter() - began:6.1f}s", flush=True)
    for base in ("A_min_stock", "B_average"):
        ok = meets_target(results["C_pharmaintel"], results[base],
                          config.MAX_FILL_RATE_DROP_PP)
        released = (results[base]["avg_inventory_rs"]
                    - results["C_pharmaintel"]["avg_inventory_rs"])
        print(f"  vs {base}: target {({True: 'MET', False: 'NOT MET'}).get(ok, 'UNAVAILABLE')}; "
              f"inventory difference Rs {released:,.0f}")

out = config.ROOT / "results" / "metrics"
out.mkdir(parents=True, exist_ok=True)
summary = pd.DataFrame(rows)
summary.to_csv(out / "summary.csv", index=False)
pd.concat(series).to_csv(out / "daily.csv", index=False)
columns = ["scenario", "strategy", "avg_inventory_rs", "fill_rate_pct",
           "essential_fill_pct", "expiry_loss_rs", "inv_adjusted_gp_rs", "cap_breaches"]
print(f"\nSYNTHETIC SIMULATION, {len(demand)} days, one seed")
print(summary[columns].round(1).to_string(index=False))
