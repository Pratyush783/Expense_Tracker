import sqlite3

import pytest
from werkzeug.security import check_password_hash

from database.db import get_db, init_db, seed_db


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "sub" / "test.db"))


def test_get_db_sets_row_factory_and_foreign_keys():
    conn = get_db()
    assert conn.row_factory is sqlite3.Row
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()


def test_init_db_creates_tables_and_is_idempotent():
    init_db()
    init_db()
    conn = get_db()
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert {"users", "expenses"} <= tables


def test_email_must_be_unique():
    init_db()
    conn = get_db()
    conn.execute("INSERT INTO users (name, email, password_hash) VALUES ('A', 'a@x.com', 'h')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users (name, email, password_hash) VALUES ('B', 'a@x.com', 'h')")
    conn.close()


def test_expense_requires_existing_user_and_positive_amount():
    init_db()
    conn = get_db()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO expenses (user_id, amount, category, date) VALUES (999, 10, 'Food', '2026-12-01')")
    conn.execute("INSERT INTO users (name, email, password_hash) VALUES ('A', 'a@x.com', 'h')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO expenses (user_id, amount, category, date) VALUES (1, -5, 'Food', '2026-12-01')")
    conn.close()


def test_deleting_user_deletes_their_expenses():
    init_db()
    seed_db()
    conn = get_db()
    conn.execute("DELETE FROM users")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0] == 0
    conn.close()


def test_seed_db_inserts_demo_data_once():
    init_db()
    seed_db()
    seed_db()
    conn = get_db()
    users = conn.execute("SELECT * FROM users").fetchall()
    n_expenses = conn.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
    conn.close()
    assert len(users) == 1
    assert users[0]["email"] == "demo@spendly.com"
    assert check_password_hash(users[0]["password_hash"], "demo1234")
    assert n_expenses == 7
