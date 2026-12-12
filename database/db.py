"""Database helpers for Spendly (SQLite).

The database file defaults to ``expense_tracker.db`` at the repo root. Set the
``DATABASE_PATH`` environment variable to store it elsewhere — on Azure App
Service use ``/home/data/expense_tracker.db`` so data survives restarts and
redeploys.
"""

import os
import sqlite3

from werkzeug.security import generate_password_hash

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB_PATH = os.path.join(_REPO_ROOT, "expense_tracker.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS expenses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    amount      REAL    NOT NULL CHECK (amount > 0),
    category    TEXT    NOT NULL,
    date        TEXT    NOT NULL,          -- ISO format: YYYY-MM-DD
    description TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses (user_id, date);
"""


def _db_path():
    return os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)


def get_db():
    """Return a SQLite connection with dict-like rows and foreign keys enabled.

    The caller is responsible for closing it (or use it as ``with closing(...)``).
    """
    path = _db_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create all tables if they don't exist yet. Safe to call repeatedly."""
    conn = get_db()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


SAMPLE_EXPENSES = [
    (450.00, "Food", "2026-12-01", "Lunch with team"),
    (1200.00, "Transport", "2026-12-02", "Monthly metro card"),
    (2499.00, "Shopping", "2026-12-03", "Winter jacket"),
    (850.50, "Bills", "2026-12-04", "Electricity bill"),
    (320.00, "Food", "2026-12-05", "Groceries"),
    (599.00, "Entertainment", "2026-12-06", "Movie tickets"),
    (150.00, "Transport", "2026-12-07", "Auto rickshaw"),
]


def seed_db():
    """Insert a demo user and sample expenses for local development.

    Does nothing if any user already exists, so it is safe to run repeatedly.
    Demo login: demo@spendly.com / demo1234
    """
    conn = get_db()
    try:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return
        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            ("Demo User", "demo@spendly.com", generate_password_hash("demo1234", method="pbkdf2:sha256")),
        )
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description)"
            " VALUES (?, ?, ?, ?, ?)",
            [(cur.lastrowid, *row) for row in SAMPLE_EXPENSES],
        )
        conn.commit()
    finally:
        conn.close()
