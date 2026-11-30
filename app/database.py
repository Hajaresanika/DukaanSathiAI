
import os
import sqlite3
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "dukaansathi.db"

CATALOG = {
    "rice": ("Rice / चावल / तांदूळ", "kg", 60),
    "wheat": ("Wheat / गेहूं / गहू", "kg", 45),
    "sugar": ("Sugar / चीनी / साखर", "kg", 44),
    "oil": ("Cooking oil / तेल", "litre", 150),
    "milk": ("Milk / दूध", "litre", 30),
    "tea": ("Tea / चाय / चहा", "pack", 120),
    "soap": ("Soap / साबुन", "piece", 35),
    "dal": ("Dal / दाल", "kg", 110),
}

DEFAULT_BUSINESS_ID = "default"


def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with get_connection() as conn:

        # Create database tables and indexes
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS businesses (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            business_type TEXT NOT NULL DEFAULT 'grocery',
            language TEXT NOT NULL DEFAULT 'hi-IN',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS products (
            id TEXT PRIMARY KEY,
            business_id TEXT NOT NULL,
            catalog_key TEXT NOT NULL,
            name TEXT NOT NULL,
            unit TEXT NOT NULL,
            price REAL NOT NULL DEFAULT 0,
            stock REAL NOT NULL DEFAULT 0,
            low_stock_threshold REAL NOT NULL DEFAULT 5,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(business_id, catalog_key),
            FOREIGN KEY(business_id) REFERENCES businesses(id)
        );

        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            business_id TEXT NOT NULL,
            customer TEXT NOT NULL,
            speaker_role TEXT NOT NULL DEFAULT 'customer',
            transcript TEXT NOT NULL,
            total REAL NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(business_id) REFERENCES businesses(id)
        );

        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT NOT NULL,
            product_id TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit TEXT NOT NULL,
            unit_price REAL NOT NULL,
            total REAL NOT NULL,
            FOREIGN KEY(order_id) REFERENCES orders(id),
            FOREIGN KEY(product_id) REFERENCES products(id)
        );

        CREATE TABLE IF NOT EXISTS stock_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            business_id TEXT NOT NULL,
            product_id TEXT NOT NULL,
            movement_type TEXT NOT NULL,
            quantity REAL NOT NULL,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(business_id) REFERENCES businesses(id),
            FOREIGN KEY(product_id) REFERENCES products(id)
        );

        CREATE INDEX IF NOT EXISTS idx_products_business
        ON products(business_id);

        CREATE INDEX IF NOT EXISTS idx_orders_business
        ON orders(business_id);

        CREATE INDEX IF NOT EXISTS idx_stock_business
        ON stock_movements(business_id);
        """)

        # Safe migration: add is_active only if missing
        product_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(products)"
            ).fetchall()
        }

        if "is_active" not in product_columns:
            conn.execute("""
                ALTER TABLE products
                ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1
            """)
            print("Added products.is_active column.")

        # Create default business if it does not exist
        conn.execute("""
            INSERT OR IGNORE INTO businesses
            (id, name, business_type, language)
            VALUES (?, ?, ?, ?)
        """, (
            DEFAULT_BUSINESS_ID,
            "My Shop",
            "grocery",
            "hi-IN"
        ))

        # Insert default catalog products without replacing existing data
        for product_key, (name, unit, price) in CATALOG.items():
            product_id = f"{DEFAULT_BUSINESS_ID}:{product_key}"

            conn.execute("""
                INSERT OR IGNORE INTO products
                (id, business_id, catalog_key, name, unit, price, stock)
                VALUES (?, ?, ?, ?, ?, ?, 0)
            """, (
                product_id,
                DEFAULT_BUSINESS_ID,
                product_key,
                name,
                unit,
                price
            ))


if __name__ == "__main__":
    init_db()
    print("DukaanSathi AI database initialized successfully.")
    print("Database:", DB_PATH)
