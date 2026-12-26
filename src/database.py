"""SQLite schema and connections. Money is integer paise; dates are ISO text."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS suppliers (
  supplier_id INTEGER PRIMARY KEY,
  supplier_name TEXT NOT NULL UNIQUE,
  lead_time_days INTEGER NOT NULL CHECK (lead_time_days >= 1)
) STRICT;

CREATE TABLE IF NOT EXISTS products (
  product_id INTEGER PRIMARY KEY,
  product_name TEXT NOT NULL UNIQUE,
  category TEXT NOT NULL,
  base_unit TEXT NOT NULL,
  selling_price_paise INTEGER NOT NULL CHECK (selling_price_paise > 0),
  purchase_cost_paise INTEGER NOT NULL CHECK (purchase_cost_paise > 0),
  pack_size INTEGER NOT NULL CHECK (pack_size > 0),
  min_order_packs INTEGER NOT NULL DEFAULT 1 CHECK (min_order_packs > 0),
  essential_stock INTEGER NOT NULL DEFAULT 0 CHECK (essential_stock >= 0),
  supplier_id INTEGER NOT NULL REFERENCES suppliers
) STRICT;

CREATE TABLE IF NOT EXISTS purchase_orders (
  order_id INTEGER PRIMARY KEY,
  product_id INTEGER NOT NULL REFERENCES products,
  supplier_id INTEGER NOT NULL REFERENCES suppliers,
  order_date TEXT NOT NULL CHECK (date(order_date, '+0 days') IS order_date),
  expected_arrival_date TEXT NOT NULL
    CHECK (date(expected_arrival_date, '+0 days') IS expected_arrival_date
           AND expected_arrival_date > order_date),
  received_date TEXT CHECK (received_date IS NULL OR
    (date(received_date, '+0 days') IS received_date AND received_date > order_date)),
  ordered_quantity INTEGER NOT NULL CHECK (ordered_quantity > 0),
  unit_cost_paise INTEGER NOT NULL CHECK (unit_cost_paise > 0),
  status TEXT NOT NULL CHECK (status IN ('Pending','Received','Cancelled')),
  CHECK ((status = 'Received') = (received_date IS NOT NULL))
) STRICT;

CREATE TABLE IF NOT EXISTS batches (
  batch_id INTEGER PRIMARY KEY,
  product_id INTEGER NOT NULL REFERENCES products,
  order_id INTEGER UNIQUE REFERENCES purchase_orders,
  received_date TEXT NOT NULL CHECK (date(received_date, '+0 days') IS received_date),
  expiry_date TEXT NOT NULL
    CHECK (date(expiry_date, '+0 days') IS expiry_date AND expiry_date >= received_date),
  received_quantity INTEGER NOT NULL CHECK (received_quantity > 0),
  unit_cost_paise INTEGER NOT NULL CHECK (unit_cost_paise > 0)
) STRICT;

CREATE TABLE IF NOT EXISTS inventory_movements (
  movement_id INTEGER PRIMARY KEY,
  batch_id INTEGER NOT NULL REFERENCES batches,
  movement_date TEXT NOT NULL CHECK (date(movement_date, '+0 days') IS movement_date),
  movement_type TEXT NOT NULL CHECK (movement_type IN
    ('Opening','Purchase','Sale','Expiry','Return','Adjustment')),
  quantity_change INTEGER NOT NULL CHECK (quantity_change != 0),
  CHECK (movement_type NOT IN ('Opening','Purchase') OR quantity_change > 0),
  CHECK (movement_type NOT IN ('Sale','Expiry','Return') OR quantity_change < 0)
) STRICT;

CREATE TABLE IF NOT EXISTS daily_sales (
  sale_date TEXT NOT NULL CHECK (date(sale_date, '+0 days') IS sale_date),
  product_id INTEGER NOT NULL REFERENCES products,
  units_sold INTEGER NOT NULL CHECK (units_sold >= 0),
  revenue_paise INTEGER NOT NULL CHECK (revenue_paise >= 0),
  cogs_paise INTEGER NOT NULL CHECK (cogs_paise >= 0),
  stockout_flag INTEGER NOT NULL CHECK (stockout_flag IN (0,1)),
  PRIMARY KEY (sale_date, product_id)
) STRICT;

CREATE INDEX IF NOT EXISTS ix_movement_batch ON inventory_movements(batch_id);
CREATE INDEX IF NOT EXISTS ix_batch_product ON batches(product_id, expiry_date);
CREATE INDEX IF NOT EXISTS ix_order_status ON purchase_orders(status, expected_arrival_date);

CREATE TRIGGER IF NOT EXISTS order_matches_product BEFORE INSERT ON purchase_orders
WHEN EXISTS (SELECT 1 FROM products p WHERE p.product_id = NEW.product_id
  AND (NEW.ordered_quantity % p.pack_size != 0 OR p.supplier_id != NEW.supplier_id))
BEGIN SELECT RAISE(ABORT, 'order breaks pack size or supplier'); END;

CREATE TRIGGER IF NOT EXISTS batch_matches_order BEFORE INSERT ON batches
WHEN NEW.order_id IS NOT NULL AND NEW.product_id !=
  (SELECT product_id FROM purchase_orders WHERE order_id = NEW.order_id)
BEGIN SELECT RAISE(ABORT, 'batch product differs from order'); END;

CREATE TRIGGER IF NOT EXISTS no_negative_stock BEFORE INSERT ON inventory_movements
WHEN COALESCE((SELECT SUM(quantity_change) FROM inventory_movements
  WHERE batch_id = NEW.batch_id), 0) + NEW.quantity_change < 0
BEGIN SELECT RAISE(ABORT, 'stock would be negative'); END;

CREATE TRIGGER IF NOT EXISTS no_expired_sale BEFORE INSERT ON inventory_movements
WHEN NEW.movement_type = 'Sale' AND NEW.movement_date >
  (SELECT expiry_date FROM batches WHERE batch_id = NEW.batch_id)
BEGIN SELECT RAISE(ABORT, 'cannot sell expired stock'); END;
"""

SIM_SCHEMA = """
CREATE TABLE IF NOT EXISTS simulation_demand (
  demand_date TEXT NOT NULL CHECK (date(demand_date, '+0 days') IS demand_date),
  product_id INTEGER NOT NULL,
  actual_demand INTEGER NOT NULL CHECK (actual_demand >= 0),
  PRIMARY KEY (demand_date, product_id)
) STRICT;
"""


@contextmanager
def connect(path):
    """Commit on success, roll back on error, always close."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialise(path, schema=SCHEMA):
    """Create missing objects. Never drops data."""
    with connect(path) as conn:
        conn.executescript(schema)
