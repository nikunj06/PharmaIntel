"""Assembles today's purchasing plan for the script and the dashboard."""
from datetime import date

import pandas as pd

from src.forecasting import evaluate, latest_forecast
from src.procurement import optimise


def build_plan(conn, raw, cap, holding_rate, shelf_days):
    """The plan replaces the baseline's own order on the as-of date."""
    as_of = raw.index[-1].date()
    products = pd.read_sql(
        "SELECT p.*, s.lead_time_days AS lead FROM products p "
        "JOIN suppliers s USING (supplier_id)", conn)
    stock = pd.read_sql(
        """SELECT b.batch_id, b.product_id, b.expiry_date, b.unit_cost_paise AS cost,
                  SUM(m.quantity_change) AS qty
           FROM batches b JOIN inventory_movements m USING (batch_id)
           GROUP BY b.batch_id HAVING qty > 0""", conn)
    pending = {}
    for pid, due, qty in conn.execute(
            "SELECT product_id, expected_arrival_date, ordered_quantity FROM purchase_orders "
            "WHERE status = 'Pending' AND order_date < ?", (as_of.isoformat(),)):
        pending.setdefault(pid, []).append((date.fromisoformat(due), qty))
    models = {}
    for h in sorted(set(products["lead"])):
        _, best, sigma = evaluate(raw, int(h))
        models[h] = (latest_forecast(raw, int(h), best), sigma)
    items = []
    for p in products.itertuples():
        rate, sigma = models[p.lead]
        batches = [{"batch_id": b.batch_id, "expiry": date.fromisoformat(b.expiry_date),
                    "qty": b.qty, "cost": b.cost}
                   for b in stock[stock["product_id"] == p.product_id].itertuples()]
        items.append({
            "name": p.product_name, "lead": p.lead, "pack": p.pack_size,
            "min_packs": p.min_order_packs, "cost": p.purchase_cost_paise,
            "price": p.selling_price_paise, "essential": p.essential_stock,
            "rate": float(rate[p.product_id]), "sigma": float(sigma[p.product_id]),
            "pending": pending.get(p.product_id, []),
            "batches": [b for b in batches if b["expiry"] > as_of]})
    return pd.DataFrame(optimise(items, cap, as_of, holding_rate, shelf_days))
