"""FEFO, expiry projection and inventory analytics."""
import math
from datetime import date

import pandas as pd


def fefo(batches, demand, day):
    """Consume usable batches, earliest expiry first. Mutates qty.

    Returns [(batch_id, units, unit_cost)].
    """
    used = []
    for b in sorted(batches, key=lambda b: (b["expiry"], b["batch_id"])):
        if demand <= 0:
            break
        if b["expiry"] < day or b["qty"] <= 0:
            continue
        take = min(b["qty"], demand)
        b["qty"] -= take
        demand -= take
        used.append((b["batch_id"], take, b["cost"]))
    return used


def project_expiry(batches, daily_rate, as_of):
    """Units left unsold per batch, assuming a constant rate after as_of."""
    consumed, result = 0, {}
    for b in sorted(batches, key=lambda b: (b["expiry"], b["batch_id"])):
        sellable = math.floor(daily_rate * max(0, (b["expiry"] - as_of).days))
        take = min(b["qty"], max(0, sellable - consumed))
        consumed += take
        result[b["batch_id"]] = b["qty"] - take
    return result


def abc_classes(value):
    """A: first 80% of cumulative value, B: next 15%, C: rest."""
    ordered = value.sort_values(ascending=False, kind="stable")
    before = ordered.cumsum() - ordered
    share = before / max(ordered.sum(), 1)
    return share.map(lambda s: "A" if s < 0.80 else "B" if s < 0.95 else "C")


def analyse(conn):
    """One row per product, as of the latest recorded sales date.

    predicted_unsold uses the 30-day mean until forecasting replaces it.
    """
    products = pd.read_sql("SELECT * FROM products", conn).set_index("product_id")
    sales = pd.read_sql("SELECT * FROM daily_sales", conn)
    stock = pd.read_sql(
        """SELECT b.batch_id, b.product_id, b.expiry_date, b.unit_cost_paise AS cost,
                  SUM(m.quantity_change) AS qty
           FROM batches b JOIN inventory_movements m USING (batch_id)
           GROUP BY b.batch_id HAVING qty > 0""", conn)
    dates = sorted(sales["sale_date"].unique())
    as_of = date.fromisoformat(dates[-1])
    out = products[["product_name", "category", "essential_stock"]].copy()
    for window in (7, 30, 90):
        recent = sales[sales["sale_date"].isin(dates[-window:])]
        out[f"avg_{window}d"] = recent.groupby("product_id")["units_sold"].mean()
    out["stockout_days_30d"] = sales[sales["sale_date"].isin(dates[-30:])].groupby(
        "product_id")["stockout_flag"].sum()

    rows = []
    for pid in out.index:
        batches = [{"batch_id": r.batch_id, "expiry": date.fromisoformat(r.expiry_date),
                    "qty": r.qty, "cost": r.cost}
                   for r in stock[stock["product_id"] == pid].itertuples()]
        usable = [b for b in batches if b["expiry"] > as_of]
        unsold = project_expiry(usable, out.at[pid, "avg_30d"], as_of)
        units = sum(b["qty"] for b in usable)
        rate = out.at[pid, "avg_30d"]
        rows.append({
            "product_id": pid,
            "usable_units": units,
            "value_paise": sum(b["qty"] * b["cost"] for b in usable),
            "days_cover": units / rate if rate > 0 else None,
            "predicted_unsold": sum(unsold.values()),
            "exposure_paise": sum(unsold[b["batch_id"]] * b["cost"] for b in usable),
        })
    out = out.join(pd.DataFrame(rows).set_index("product_id"))
    out["abc"] = abc_classes(sales.groupby("product_id")["cogs_paise"].sum())
    out["slow_moving"] = (out["avg_30d"] == 0) | (out["days_cover"] > 90)
    return out
