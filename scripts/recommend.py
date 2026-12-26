"""Write today's purchasing plan to results/recommendations.csv."""
import json

import config
from src.database import connect
from src.forecasting import sales_matrix
from src.service import build_plan

cap = json.loads((config.DATA_DIR / "scenario.json").read_text())["daily_cap_paise"]
with connect(config.DB_PATH) as conn:
    plan = build_plan(conn, sales_matrix(conn), cap,
                      config.HOLDING_RATE_ANNUAL, config.ASSUMED_SHELF_DAYS)
out = config.ROOT / "results" / "recommendations.csv"
out.parent.mkdir(exist_ok=True)
plan.to_csv(out, index=False)
spent = 0 if plan.empty else plan["cost_paise"].sum()
print(f"{len(plan)} rows, Rs {spent / 100:,.0f} of Rs {cap / 100:,.0f} cap. Saved: {out}")
