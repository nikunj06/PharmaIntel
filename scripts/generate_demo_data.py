"""Usage: python -m scripts.generate_demo_data [dev|full] [--reset]"""
import argparse
import json

import config
from src.data_generator import generate
from src.database import SIM_SCHEMA, connect, initialise
from src.inventory import analyse

parser = argparse.ArgumentParser()
parser.add_argument("mode", nargs="?", default="dev", choices=config.MODES)
parser.add_argument("--reset", action="store_true", help="delete existing databases")
args = parser.parse_args()

paths = (config.DB_PATH, config.SIM_DB_PATH)
if args.reset:
    for path in paths:
        path.unlink(missing_ok=True)
initialise(config.DB_PATH)
initialise(config.SIM_DB_PATH, SIM_SCHEMA)
with connect(config.DB_PATH) as conn:
    if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]:
        raise SystemExit("Data already exists. Use --reset to replace it.")

m = config.MODES[args.mode]
data = generate(m["products"], m["history_days"], m["eval_days"],
                config.SUPPLIERS, config.LEAD_TIME_DAYS, config.SEED)


def insert(conn, table):
    rows = data[table]
    marks = ",".join("?" * len(rows[0]))
    conn.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)


with connect(config.DB_PATH) as conn:
    for table in ("suppliers", "products", "purchase_orders", "batches",
                  "inventory_movements", "daily_sales"):
        insert(conn, table)
with connect(config.SIM_DB_PATH) as conn:
    insert(conn, "simulation_demand")

cap = round(data["mean_daily_spend_paise"] * config.BUDGET_MULTIPLIER)
(config.DATA_DIR / "scenario.json").write_text(json.dumps(
    {"mode": args.mode, "seed": config.SEED, "daily_cap_paise": cap}))

with connect(config.DB_PATH) as conn:
    report = analyse(conn)
    expired = conn.execute(
        """SELECT COALESCE(SUM(-m.quantity_change * b.unit_cost_paise), 0)
           FROM inventory_movements m JOIN batches b USING (batch_id)
           WHERE movement_type = 'Expiry'""").fetchone()[0]
    stockouts = conn.execute("SELECT AVG(stockout_flag) FROM daily_sales").fetchone()[0]
print(f"Products: {len(report)}  Orders: {len(data['purchase_orders'])}")
print(f"Daily cap: Rs {cap / 100:,.0f}")
print(f"Inventory value: Rs {report['value_paise'].sum() / 100:,.0f}")
print(f"Historical expiry losses: Rs {expired / 100:,.0f}")
print(f"Predicted expiry exposure: Rs {report['exposure_paise'].sum() / 100:,.0f}")
print(f"Product-days with stockout: {stockouts:.1%}")
