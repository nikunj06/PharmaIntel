"""Validate four CSV tables and analyse them in a throwaway database."""
import tempfile
from pathlib import Path

import pandas as pd

from src.data_generator import generate
from src.database import connect, initialise
from src.forecasting import sales_matrix
from src.inventory import analyse
from src.service import build_plan

COLUMNS = {
    "suppliers": ["supplier_id", "supplier_name", "lead_time_days"],
    "products": ["product_id", "product_name", "category", "base_unit",
                 "selling_price_rs", "purchase_cost_rs", "pack_size",
                 "min_order_packs", "essential_stock", "supplier_id"],
    "sales": ["sale_date", "product_id", "units_sold", "stockout_flag"],
    "batches": ["batch_id", "product_id", "received_date", "expiry_date",
                "quantity", "unit_cost_rs"],
}
KEYS = {"suppliers": ["supplier_id"], "products": ["product_id"],
        "sales": ["sale_date", "product_id"], "batches": ["batch_id"]}
WHOLE = {"supplier_id": 1, "lead_time_days": 1, "product_id": 1, "pack_size": 1,
         "min_order_packs": 1, "essential_stock": 0, "units_sold": 0,
         "stockout_flag": 0, "batch_id": 1, "quantity": 1}  # column: minimum
MIN_HISTORY_DAYS = 90


def sample_tables():
    """A small valid synthetic dataset, doubling as the import template."""
    d = generate(5, 100, 0, 2, (1, 3), 7)
    left = {}
    for _, bid, _, _, change in d["inventory_movements"]:
        left[bid] = left.get(bid, 0) + change
    products = [(*p[:4], p[4] / 100, p[5] / 100, *p[6:]) for p in d["products"]]
    return {
        "suppliers": pd.DataFrame(d["suppliers"], columns=COLUMNS["suppliers"]),
        "products": pd.DataFrame(products, columns=COLUMNS["products"]),
        "sales": pd.DataFrame([(r[0], r[1], r[2], r[5]) for r in d["daily_sales"]],
                              columns=COLUMNS["sales"]),
        "batches": pd.DataFrame(
            [(b[0], b[1], b[3], b[4], left[b[0]], b[6] / 100)
             for b in d["batches"] if left[b[0]] > 0], columns=COLUMNS["batches"]),
    }


def validate(tables):
    """Return (clean tables, errors). No row is silently dropped."""
    errors, clean = [], {}
    for name, columns in COLUMNS.items():
        frame = tables[name].copy()
        missing = [c for c in columns if c not in frame]
        if missing or frame.empty:
            errors.append(f"{name}: empty or missing columns {missing}")
            continue
        frame = frame[columns]
        if frame.isna().any().any():
            errors.append(f"{name}: blank values")
        for c in columns:
            if c in WHOLE or c.endswith("_rs"):
                number = pd.to_numeric(frame[c], errors="coerce")
                if c in WHOLE:
                    bad = number.isna() | (number % 1 != 0) | (number < WHOLE[c])
                else:
                    bad = number.isna() | (number < 0.01) | (number > 1e7)
                if bad.any():
                    errors.append(f"{name}.{c}: {bad.sum()} invalid values")
                frame[c] = number
            elif c.endswith("_date"):
                parsed = pd.to_datetime(frame[c], format="%Y-%m-%d", errors="coerce")
                if parsed.isna().any():
                    errors.append(f"{name}.{c}: use YYYY-MM-DD")
                frame[c] = parsed
        if frame.duplicated(KEYS[name]).any():
            errors.append(f"{name}: duplicate {KEYS[name]}")
        clean[name] = frame
    if errors:
        return clean, errors

    suppliers, products = clean["suppliers"], clean["products"]
    sales, batches = clean["sales"], clean["batches"]
    for name in ("suppliers", "products"):
        column = f"{name[:-1]}_name"
        if clean[name][column].duplicated().any():
            errors.append(f"{name}: duplicate names")
    if not products["supplier_id"].isin(suppliers["supplier_id"]).all():
        errors.append("products: unknown supplier_id")
    for name, frame in (("sales", sales), ("batches", batches)):
        if not frame["product_id"].isin(products["product_id"]).all():
            errors.append(f"{name}: unknown product_id")
    if not sales["stockout_flag"].isin([0, 1]).all():
        errors.append("sales.stockout_flag: use 0 or 1")
    days = (sales["sale_date"].max() - sales["sale_date"].min()).days + 1
    gaps = days * len(products) - len(sales)
    if gaps > 0:
        errors.append(f"sales: {gaps} product-days missing (enter zero sales as 0)")
    if days < MIN_HISTORY_DAYS:
        errors.append(f"sales: need at least {MIN_HISTORY_DAYS} days, got {days}")
    if (batches["expiry_date"] < batches["received_date"]).any():
        errors.append("batches: expiry before receipt")
    if (batches["received_date"] > sales["sale_date"].max()).any():
        errors.append("batches: received after the last sales date")
    return clean, errors


def analyse_upload(clean, cap_rupees, holding_rate, shelf_days):
    """Outstanding orders are not imported; cost of sales is estimated."""
    paise = lambda s: (s * 100).round().astype(int)
    products = clean["products"]
    price = dict(zip(products["product_id"], paise(products["selling_price_rs"])))
    cost = dict(zip(products["product_id"], paise(products["purchase_cost_rs"])))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "upload.db"
        initialise(path)
        with connect(path) as conn:
            def insert(table, rows):
                marks = ",".join("?" * len(rows[0]))
                conn.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)

            def native(frame):
                return frame.astype(object).values.tolist()

            insert("suppliers", native(clean["suppliers"]))
            frame = products.copy()
            for c in ("selling_price_rs", "purchase_cost_rs"):
                frame[c] = paise(frame[c])
            insert("products", native(frame))
            insert("daily_sales", [
                (r.sale_date.date().isoformat(), int(r.product_id), int(r.units_sold),
                 int(r.units_sold * price[r.product_id]),
                 int(r.units_sold * cost[r.product_id]), int(r.stockout_flag))
                for r in clean["sales"].itertuples()])
            for r in clean["batches"].itertuples():
                received = r.received_date.date().isoformat()
                insert("batches", [(
                    int(r.batch_id), int(r.product_id), None, received,
                    r.expiry_date.date().isoformat(), int(r.quantity),
                    int(round(r.unit_cost_rs * 100)))])
                insert("inventory_movements", [(
                    None, int(r.batch_id), received, "Opening", int(r.quantity))])
        with connect(path) as conn:
            report = analyse(conn).reset_index()
            plan = build_plan(conn, sales_matrix(conn), int(cap_rupees * 100),
                              holding_rate, shelf_days)
    return report, plan
