import os
import sqlite3
import sys
import threading
from contextlib import contextmanager

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if getattr(sys, "frozen", False):
    APP_DATA_ROOT = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    DATA_DIR = os.path.join(APP_DATA_ROOT, "QizhengTong", "data")
else:
    DATA_DIR = os.path.join(ROOT, "data")
DB_PATH = os.environ.get("QZT_DB_PATH", os.path.join(DATA_DIR, "operations.db"))
LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT, name TEXT, role TEXT, active INTEGER DEFAULT 1, created_at TEXT);
CREATE TABLE IF NOT EXISTS shops(id INTEGER PRIMARY KEY, name TEXT, platform TEXT, code TEXT UNIQUE, status TEXT, manager TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT, category TEXT, brand TEXT, price REAL, cost REAL, status TEXT, description TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS shop_products(id INTEGER PRIMARY KEY, shop_id INTEGER, product_id INTEGER, platform_sku TEXT, listing_status TEXT, price REAL, updated_at TEXT, UNIQUE(shop_id, product_id));
CREATE TABLE IF NOT EXISTS inventory(id INTEGER PRIMARY KEY, shop_id INTEGER, product_id INTEGER, available INTEGER DEFAULT 0, locked INTEGER DEFAULT 0, threshold INTEGER DEFAULT 10, updated_at TEXT, UNIQUE(shop_id, product_id));
CREATE TABLE IF NOT EXISTS inventory_logs(id INTEGER PRIMARY KEY, shop_id INTEGER, product_id INTEGER, delta INTEGER, reason TEXT, reference TEXT, actor TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, order_no TEXT UNIQUE, shop_id INTEGER, buyer TEXT, amount REAL, status TEXT, payment_status TEXT, shipping_status TEXT, placed_at TEXT, updated_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS order_lines(id INTEGER PRIMARY KEY, order_id INTEGER, product_id INTEGER, quantity INTEGER, unit_price REAL);
CREATE TABLE IF NOT EXISTS tickets(id INTEGER PRIMARY KEY, ticket_no TEXT UNIQUE, order_id INTEGER, shop_id INTEGER, type TEXT, priority TEXT, status TEXT, title TEXT, detail TEXT, assignee TEXT, source TEXT, due_at TEXT, created_at TEXT, updated_at TEXT, resolution TEXT);
CREATE TABLE IF NOT EXISTS ticket_events(id INTEGER PRIMARY KEY, ticket_id INTEGER, event TEXT, actor TEXT, detail TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, shop_id INTEGER, product_id INTEGER, reviewer TEXT, rating INTEGER, content TEXT, sentiment TEXT, confidence REAL, topics TEXT, reviewed INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS competitors(id INTEGER PRIMARY KEY, name TEXT, url TEXT, product_id INTEGER, shop_id INTEGER, enabled INTEGER DEFAULT 1, threshold REAL DEFAULT 5, created_at TEXT);
CREATE TABLE IF NOT EXISTS price_records(id INTEGER PRIMARY KEY, competitor_id INTEGER, price REAL, recorded_at TEXT);
CREATE TABLE IF NOT EXISTS fulfillment_batches(id INTEGER PRIMARY KEY, batch_no TEXT UNIQUE, shop_id INTEGER, status TEXT, carrier TEXT, tracking_no TEXT, created_by TEXT, created_at TEXT, shipped_at TEXT);
CREATE TABLE IF NOT EXISTS fulfillment_items(id INTEGER PRIMARY KEY, batch_id INTEGER, order_id INTEGER, UNIQUE(batch_id, order_id));
CREATE TABLE IF NOT EXISTS campaigns(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, shop_id INTEGER, starts_at TEXT, ends_at TEXT, discount REAL, status TEXT, owner TEXT, notes TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS campaign_products(id INTEGER PRIMARY KEY, campaign_id INTEGER, product_id INTEGER);
CREATE TABLE IF NOT EXISTS product_price_history(id INTEGER PRIMARY KEY, product_id INTEGER, old_price REAL, new_price REAL, reason TEXT, source TEXT, actor TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, title TEXT, category TEXT, shop_id INTEGER, source_type TEXT, source_id INTEGER, assignee TEXT, priority TEXT, status TEXT, due_at TEXT, detail TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS templates(id INTEGER PRIMARY KEY, name TEXT, category TEXT, trigger_key TEXT, content TEXT, enabled INTEGER DEFAULT 1, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, shop_id INTEGER, order_id INTEGER, customer TEXT, template_id INTEGER, content TEXT, status TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS sync_runs(id INTEGER PRIMARY KEY, domain TEXT, shop_id INTEGER, mode TEXT, status TEXT, fetched INTEGER, changed INTEGER, errors TEXT, started_at TEXT, finished_at TEXT);
CREATE TABLE IF NOT EXISTS audit_logs(id INTEGER PRIMARY KEY, actor TEXT, action TEXT, target_type TEXT, target_id INTEGER, detail TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS idx_orders_shop_status ON orders(shop_id, status);
CREATE INDEX IF NOT EXISTS idx_orders_placed ON orders(placed_at);
CREATE INDEX IF NOT EXISTS idx_tickets_status_priority ON tickets(status, priority);
CREATE INDEX IF NOT EXISTS idx_tasks_assignee_status ON tasks(assignee, status);
CREATE INDEX IF NOT EXISTS idx_reviews_product ON reviews(product_id, created_at);
CREATE INDEX IF NOT EXISTS idx_inventory_shop_product ON inventory(shop_id, product_id);
CREATE INDEX IF NOT EXISTS idx_price_competitor_time ON price_records(competitor_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_fulfillment_shop_status ON fulfillment_batches(shop_id,status);
CREATE INDEX IF NOT EXISTS idx_fulfillment_order ON fulfillment_items(order_id);
CREATE INDEX IF NOT EXISTS idx_price_history_product_time ON product_price_history(product_id,created_at);
"""


@contextmanager
def connect(write=False):
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        if write:
            with LOCK:
                yield conn
                conn.commit()
        else:
            yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize():
    with connect(write=True) as conn:
        conn.executescript(SCHEMA)
        count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if count == 0:
            from seed import load_demo_data

            load_demo_data(conn)


def rows(sql, params=()):
    with connect() as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def one(sql, params=()):
    with connect() as conn:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None


def execute(sql, params=()):
    with connect(write=True) as conn:
        cursor = conn.execute(sql, params)
        return cursor.lastrowid, cursor.rowcount


def scalar(sql, params=(), default=0):
    result = one(sql, params)
    if not result:
        return default
    return next(iter(result.values()))


def transaction(callback):
    with connect(write=True) as conn:
        return callback(conn)
