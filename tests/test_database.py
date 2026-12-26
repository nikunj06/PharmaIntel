import sqlite3

import pulp
import pytest

from src.database import connect, initialise

MOVE = ("INSERT INTO inventory_movements"
        "(batch_id, movement_date, movement_type, quantity_change) VALUES (1,?,?,?)")


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "t.db"
    initialise(path)
    with connect(path) as c:
        c.execute("INSERT INTO suppliers VALUES (1,'S',1)")
        c.execute("INSERT INTO products VALUES (1,'P','C','tablet',200,100,10,1,0,1)")
        c.execute("INSERT INTO batches VALUES (1,1,NULL,'2026-01-01','2026-01-31',50,100)")
        c.execute(MOVE, ("2026-01-01", "Opening", 50))
    return path


def test_initialise_is_idempotent_and_hides_demand(db):
    initialise(db)
    with connect(db) as c:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert c.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 1
    assert names == {"suppliers", "products", "purchase_orders", "batches",
                     "inventory_movements", "daily_sales"}


@pytest.mark.parametrize("sql", [
    "INSERT INTO suppliers VALUES (1,'T',1)",
    "INSERT INTO batches VALUES (2,99,NULL,'2026-01-01','2026-02-01',5,100)",
    "INSERT INTO batches VALUES (2,1,NULL,'2026-01-01','2026-02-30',5,100)",
    "INSERT INTO purchase_orders VALUES "
    "(1,1,1,'2026-01-01','2026-01-02',NULL,15,100,'Pending')",
])
def test_invalid_rows_rejected(db, sql):
    with pytest.raises(sqlite3.IntegrityError):
        with connect(db) as c:
            c.execute(sql)


@pytest.mark.parametrize("args", [
    ("2026-01-02", "Sale", -51),
    ("2026-02-01", "Sale", -1),
    ("2026-01-02", "Sale", 1),
])
def test_bad_movements_rejected(db, args):
    with pytest.raises(sqlite3.IntegrityError):
        with connect(db) as c:
            c.execute(MOVE, args)


def test_sale_on_expiry_date_allowed(db):
    with connect(db) as c:
        c.execute(MOVE, ("2026-01-31", "Sale", -50))


def test_failed_transaction_rolls_back(db):
    with pytest.raises(sqlite3.IntegrityError):
        with connect(db) as c:
            c.execute(MOVE, ("2026-01-02", "Sale", -10))
            c.execute(MOVE, ("2026-01-02", "Sale", -100))
    with connect(db) as c:
        total = c.execute("SELECT SUM(quantity_change) FROM inventory_movements").fetchone()[0]
    assert total == 50


def test_cbc_solves_integer_model():
    prob = pulp.LpProblem("check", pulp.LpMaximize)
    x = prob.add_variable("x", lowBound=0, cat="Integer")
    prob += x
    prob += 2 * x <= 9
    prob.solve(pulp.COIN_CMD(msg=False))
    assert x.value() == 4
