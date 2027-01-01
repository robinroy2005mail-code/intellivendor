"""Database connection, schema, and safe migration layer for IntelliVendor.

Defaults to Python's built-in SQLite (data/intellivendor.db) so the project
runs out of the box with zero database server setup. Also supports MySQL when
DATABASE_URL=mysql+pymysql://USER:PASS@HOST:PORT/DB is configured in .env.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
DEFAULT_SQLITE_PATH = DATA_DIR / "intellivendor.db"


def load_env_file(path: Path | None = None) -> None:
    """Minimal .env loader (avoids hard dependency on python-dotenv)."""
    env_path = path or (BASE_DIR / ".env")
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_env_file()

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
IS_MYSQL = DATABASE_URL.startswith("mysql")


def _mysql_connect():
    import pymysql  # type: ignore

    parsed = urlparse(DATABASE_URL.replace("mysql+pymysql://", "mysql://"))
    return pymysql.connect(
        host=parsed.hostname or "localhost",
        port=parsed.port or 3306,
        user=parsed.username or "root",
        password=parsed.password or "",
        database=(parsed.path or "/intellivendor").lstrip("/"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )


def get_connection():
    """Return a database connection for the active backend."""
    if IS_MYSQL:
        return _mysql_connect()
    conn = sqlite3.connect(str(DEFAULT_SQLITE_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _adapt_sql(sql: str) -> str:
    if IS_MYSQL:
        return sql.replace("?", "%s")
    return sql


def query_all(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(_adapt_sql(sql), params)
        rows = cur.fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def query_one(sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(_adapt_sql(sql), params)
        row = cur.fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def execute(sql: str, params: tuple[Any, ...] = ()) -> int:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(_adapt_sql(sql), params)
        conn.commit()
        return int(cur.lastrowid or 0)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'staff' CHECK (role IN ('admin', 'staff', 'vendor')),
    vendor_id     INTEGER,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS vendors (
    vendor_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor_name    TEXT NOT NULL,
    contact_person TEXT,
    email          TEXT,
    phone          TEXT,
    address        TEXT,
    upi_id         TEXT,
    category       TEXT NOT NULL DEFAULT 'General',
    status         TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Inactive', 'Under Review', 'Pending Approval')),
    created_at     TEXT DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    order_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    po_number     TEXT NOT NULL UNIQUE,
    vendor_id     INTEGER NOT NULL,
    created_by    INTEGER,
    order_date    TEXT NOT NULL,
    expected_date TEXT NOT NULL,
    total_amount  REAL NOT NULL DEFAULT 0.0,
    status        TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'Approved', 'Completed', 'Cancelled')),
    notes         TEXT,
    created_at    TEXT DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (vendor_id) REFERENCES vendors(vendor_id) ON DELETE RESTRICT,
    FOREIGN KEY (created_by) REFERENCES users(user_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    item_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL,
    item_name   TEXT NOT NULL,
    ordered_qty INTEGER NOT NULL DEFAULT 1,
    unit_price  REAL NOT NULL DEFAULT 0.0,
    FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS deliveries (
    delivery_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id        INTEGER NOT NULL,
    delivery_date   TEXT,
    ordered_qty     INTEGER NOT NULL,
    received_qty    INTEGER NOT NULL,
    accepted_qty    INTEGER NOT NULL,
    delay_days      INTEGER NOT NULL DEFAULT 0,
    delivery_status TEXT NOT NULL DEFAULT 'Pending' CHECK (delivery_status IN ('On Time', 'Delayed', 'Pending')),
    remarks         TEXT,
    created_at      TEXT DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    voucher_no     TEXT NOT NULL UNIQUE,
    order_id       INTEGER NOT NULL,
    amount         REAL NOT NULL,
    payment_date   TEXT,
    payment_method TEXT NOT NULL DEFAULT 'Bank Transfer (NEFT/RTGS)',
    reference_no   TEXT,
    status         TEXT NOT NULL DEFAULT 'Unpaid' CHECK (status IN ('Unpaid', 'Partially Paid', 'Paid', 'Pending Verification')),
    notes          TEXT,
    created_at     TEXT DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS risk_reviews (
    review_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor_id         INTEGER,
    order_id          INTEGER,
    input_late_rate   REAL NOT NULL,
    input_avg_delay   REAL NOT NULL,
    input_accept_rate REAL NOT NULL,
    input_lead_days   INTEGER NOT NULL,
    input_order_value REAL NOT NULL,
    input_category    TEXT NOT NULL,
    risk_level        TEXT NOT NULL CHECK (risk_level IN ('Low', 'Medium', 'High')),
    probability       REAL NOT NULL,
    model_version     TEXT NOT NULL,
    review_status     TEXT NOT NULL DEFAULT 'Pending Review' CHECK (review_status IN ('Pending Review', 'Acknowledged', 'Escalated', 'Dismissed')),
    reviewer_note     TEXT,
    reviewed_by       INTEGER,
    created_at        TEXT DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (vendor_id) REFERENCES vendors(vendor_id) ON DELETE SET NULL,
    FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE SET NULL,
    FOREIGN KEY (reviewed_by) REFERENCES users(user_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    title           TEXT NOT NULL,
    message         TEXT NOT NULL,
    alert_type      TEXT NOT NULL DEFAULT 'info' CHECK (alert_type IN ('info', 'success', 'warning', 'registration', 'payment')),
    link_url        TEXT,
    related_vendor_id INTEGER,
    is_read         INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_settings (
    setting_key   TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL,
    updated_at    TEXT DEFAULT (datetime('now', 'localtime'))
);
"""


def _sqlite_migrate(conn: sqlite3.Connection) -> None:
    """Safely upgrade existing v1 SQLite databases without losing data."""
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        # 1. Check users table for vendor_id column & 'vendor' role in CHECK
        user_sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()
        if user_sql_row:
            usql = user_sql_row[0] or ""
            if "vendor_id" not in usql or "'vendor'" not in usql:
                conn.executescript(
                    """
                    CREATE TABLE users_new (
                        user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
                        name          TEXT NOT NULL,
                        email         TEXT NOT NULL UNIQUE,
                        password_hash TEXT NOT NULL,
                        role          TEXT NOT NULL DEFAULT 'staff' CHECK (role IN ('admin', 'staff', 'vendor')),
                        vendor_id     INTEGER,
                        is_active     INTEGER NOT NULL DEFAULT 1,
                        created_at    TEXT DEFAULT (datetime('now', 'localtime'))
                    );
                    INSERT INTO users_new (user_id, name, email, password_hash, role, is_active, created_at)
                    SELECT user_id, name, email, password_hash, role, is_active, created_at FROM users;
                    DROP TABLE users;
                    ALTER TABLE users_new RENAME TO users;
                    """
                )

        # 2. Check vendors table for upi_id column & 'Pending Approval' status in CHECK
        vendor_sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='vendors'"
        ).fetchone()
        if vendor_sql_row:
            vsql = vendor_sql_row[0] or ""
            if "upi_id" not in vsql or "Pending Approval" not in vsql:
                conn.executescript(
                    """
                    CREATE TABLE vendors_new (
                        vendor_id      INTEGER PRIMARY KEY AUTOINCREMENT,
                        vendor_name    TEXT NOT NULL,
                        contact_person TEXT,
                        email          TEXT,
                        phone          TEXT,
                        address        TEXT,
                        upi_id         TEXT,
                        category       TEXT NOT NULL DEFAULT 'General',
                        status         TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Inactive', 'Under Review', 'Pending Approval')),
                        created_at     TEXT DEFAULT (datetime('now', 'localtime'))
                    );
                    INSERT INTO vendors_new (vendor_id, vendor_name, contact_person, email, phone, address, category, status, created_at)
                    SELECT vendor_id, vendor_name, contact_person, email, phone, address, category, status, created_at FROM vendors;
                    DROP TABLE vendors;
                    ALTER TABLE vendors_new RENAME TO vendors;
                    """
                )

        # 3. Check payments table for 'Pending Verification' status in CHECK
        pay_sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='payments'"
        ).fetchone()
        if pay_sql_row:
            psql = pay_sql_row[0] or ""
            if "Pending Verification" not in psql:
                conn.executescript(
                    """
                    CREATE TABLE payments_new (
                        payment_id     INTEGER PRIMARY KEY AUTOINCREMENT,
                        voucher_no     TEXT NOT NULL UNIQUE,
                        order_id       INTEGER NOT NULL,
                        amount         REAL NOT NULL,
                        payment_date   TEXT,
                        payment_method TEXT NOT NULL DEFAULT 'Bank Transfer (NEFT/RTGS)',
                        reference_no   TEXT,
                        status         TEXT NOT NULL DEFAULT 'Unpaid' CHECK (status IN ('Unpaid', 'Partially Paid', 'Paid', 'Pending Verification')),
                        notes          TEXT,
                        created_at     TEXT DEFAULT (datetime('now', 'localtime')),
                        FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE CASCADE
                    );
                    INSERT INTO payments_new (payment_id, voucher_no, order_id, amount, payment_date, payment_method, reference_no, status, notes, created_at)
                    SELECT payment_id, voucher_no, order_id, amount, payment_date, payment_method, reference_no, status, notes, created_at FROM payments;
                    DROP TABLE payments;
                    ALTER TABLE payments_new RENAME TO payments;
                    """
                )

        # 4. Ensure notifications table exists
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id         INTEGER NOT NULL,
                title           TEXT NOT NULL,
                message         TEXT NOT NULL,
                alert_type      TEXT NOT NULL DEFAULT 'info' CHECK (alert_type IN ('info', 'success', 'warning', 'registration', 'payment')),
                link_url        TEXT,
                related_vendor_id INTEGER,
                is_read         INTEGER NOT NULL DEFAULT 0,
                created_at      TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                setting_key   TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL,
                updated_at    TEXT DEFAULT (datetime('now', 'localtime'))
            );
            """
        )
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def init_db() -> None:
    """Create tables if they do not exist and run safe migrations."""
    if IS_MYSQL:
        schema_file = BASE_DIR / "schema_mysql.sql"
        statements = schema_file.read_text(encoding="utf-8").split(";")
        conn = get_connection()
        try:
            cur = conn.cursor()
            for stmt in statements:
                cleaned = stmt.strip()
                if not cleaned or cleaned.upper().startswith("CREATE DATABASE") or cleaned.upper().startswith("USE "):
                    continue
                cur.execute(cleaned)
            conn.commit()
        finally:
            conn.close()
        return

    conn = get_connection()
    try:
        conn.executescript(SQLITE_SCHEMA)
        _sqlite_migrate(conn)
        conn.commit()
    finally:
        conn.close()


def notify_admins(title: str, message: str, alert_type: str = "registration", link_url: str = "/notifications", related_vendor_id: int | None = None) -> None:
    """Create an in-app notification for every active admin account."""
    admins = query_all("SELECT user_id FROM users WHERE role = 'admin' AND is_active = 1")
    for adm in admins:
        execute(
            """
            INSERT INTO notifications (user_id, title, message, alert_type, link_url, related_vendor_id, is_read)
            VALUES (?, ?, ?, ?, ?, ?, 0)
            """,
            (adm["user_id"], title, message, alert_type, link_url, related_vendor_id),
        )


def get_setting(key: str, default: str = "") -> str:
    row = query_one("SELECT setting_value FROM app_settings WHERE setting_key = ?", (key,))
    return str(row["setting_value"]) if row else default


def set_setting(key: str, value: str) -> None:
    if IS_MYSQL:
        execute(
            """
            INSERT INTO app_settings (setting_key, setting_value)
            VALUES (?, ?)
            ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
            """,
            (key, value),
        )
    else:
        execute(
            """
            INSERT INTO app_settings (setting_key, setting_value)
            VALUES (?, ?)
            ON CONFLICT(setting_key) DO UPDATE SET setting_value = excluded.setting_value,
                                                    updated_at = datetime('now', 'localtime')
            """,
            (key, value),
        )


def backend_label() -> str:
    return "MySQL" if IS_MYSQL else "SQLite (MySQL-ready)"
