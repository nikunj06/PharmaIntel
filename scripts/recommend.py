"""Compare forecasts and write today's purchasing plan."""
import json
from datetime import date

import pandas as pd

import config
from src.database import connect
from src.forecasting import evaluate, latest_forecast, sales_matrix
from src.procurement import optimise

cap = json.loads((config.DATA_DIR / "scenario.json").read_text())["daily_cap_paise"]
# The plan replaces the baseline's own order on the as-of date, so that
# order is not counted as incoming stock.
with connect(config.DB_PATH) as conn:
    raw = sales_matrix(conn)
    products = pd.read_sql(
        "SELECT p.*, s.lead_time_days AS lead FROM products p "
        "JOIN suppliers s USING (supplier_id)", conn)
    stock = pd.read_sql(
        """SELECT b.batch_id, b.product_id, b.expiry_date, b.unit_cost_paise AS cost,
                  SUM(m.quantity_change) AS qty
           FROM batches b JOIN inventory_movements m USING (batch_id)
           GROUP BY b.batch_id HAVING qty > 0""", conn)
    pending = dict(conn.execute(
        "SELECT product_id, SUM(ordered_quantity) FROM purchase_orders "
        "WHERE status = 'Pending' AND order_date < "
        "(SELECT MAX(sale_date) FROM daily_sales) GROUP BY product_id"))

models = {}
for h in sorted(set(products["lead"])):
    table, best, sigma = evaluate(raw, int(h))
    models[h] = (latest_forecast(raw, int(h), best), sigma)
    print(f"\nHorizon {h} day(s), selected on validation: {best}")
    print(table.round(3).to_string(index=False))

as_of = raw.index[-1].date()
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
        "pending": pending.get(p.product_id, 0),
        "batches": [b for b in batches if b["expiry"] > as_of]})

plan = pd.DataFrame(optimise(items, cap, as_of, config.HOLDING_RATE_ANNUAL,
                             config.ASSUMED_SHELF_DAYS))
out = config.ROOT / "results" / "recommendations.csv"
out.parent.mkdir(exist_ok=True)
plan.to_csv(out, index=False)
if plan.empty:
    print("\nNothing to buy today.")
else:
    print(f"\nAs of {as_of}: {(plan['packs'] > 0).sum()} products, "
          f"Rs {plan['cost_paise'].sum() / 100:,.0f} of Rs {cap / 100:,.0f} cap")
    print(f"Unmet units: {plan['unmet_units'].sum()}  "
          f"Essential shortfall: {plan['essential_shortfall'].sum()}\nSaved: {out}")
