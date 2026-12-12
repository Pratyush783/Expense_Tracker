import pytest

from app import app as flask_app, format_date, format_inr
from database.db import get_db, init_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    init_db()
    flask_app.config["TESTING"] = True
    flask_app.config["WTF_CSRF_ENABLED"] = False  # tests/test_csrf.py covers CSRF
    with flask_app.test_client() as client:
        yield client


def signup(client, name="Asha Rao", email="asha@example.com"):
    client.post("/register", data={"name": name, "email": email, "password": "secret123"})
    with client.session_transaction() as sess:
        return sess["user_id"]


def add_expenses(user_id, rows):
    conn = get_db()
    conn.executemany(
        "INSERT INTO expenses (user_id, amount, category, date, description) VALUES (?, ?, ?, ?, ?)",
        [(user_id, *r) for r in rows],
    )
    conn.commit()
    conn.close()


@pytest.mark.parametrize(
    "value, expected",
    [
        (0, "₹0"),
        (450, "₹450"),
        (850.5, "₹850.50"),
        (1200, "₹1,200"),
        (123456.75, "₹1,23,456.75"),
        (12345678, "₹1,23,45,678"),
        (-2500, "-₹2,500"),
    ],
)
def test_inr_filter(value, expected):
    assert format_inr(value) == expected


def test_date_filter():
    assert format_date("2026-12-06") == "06 Dec 2026"
    assert format_date("2026-12-06 10:30:00", "%B %Y") == "December 2026"


def test_profile_requires_login(client):
    resp = client.get("/profile")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/login")


def test_profile_for_deleted_user_logs_out(client):
    signup(client)
    conn = get_db()
    conn.execute("DELETE FROM users")
    conn.commit()
    conn.close()
    resp = client.get("/profile")
    assert resp.headers["Location"].endswith("/login")
    with client.session_transaction() as sess:
        assert "user_id" not in sess


def test_profile_empty_state(client):
    signup(client)
    html = client.get("/profile").get_data(as_text=True)
    assert "Hi, Asha Rao" in html
    assert "asha@example.com" in html
    assert "No expenses yet" in html
    assert "₹0" in html


def test_profile_shows_totals_categories_and_recent(client):
    uid = signup(client)
    add_expenses(uid, [
        (450, "Food", "2026-12-01", "Lunch"),
        (1200, "Transport", "2026-12-02", "Metro card"),
        (320, "Food", "2026-12-05", "Groceries"),
    ])
    html = client.get("/profile").get_data(as_text=True)
    assert "₹1,970" in html               # total
    assert ">3<" in html                  # expense count
    assert "Transport" in html and "Metro card" in html
    assert "₹770" in html                 # Food total (450 + 320)
    # newest expense is listed first
    assert html.index("Groceries") < html.index("Metro card") < html.index("Lunch")
    assert "No expenses yet" not in html


def test_profile_only_shows_own_expenses(client):
    other = signup(client, name="Other", email="other@example.com")
    add_expenses(other, [(9999, "Shopping", "2026-12-01", "Someone else's TV")])
    client.get("/logout")

    signup(client)
    html = client.get("/profile").get_data(as_text=True)
    assert "Someone else" not in html
    assert "₹9,999" not in html
    assert "No expenses yet" in html


def test_profile_escapes_user_content(client):
    uid = signup(client, name="<script>alert(1)</script>")
    add_expenses(uid, [(10, "Food", "2026-12-01", "<b>bold</b>")])
    html = client.get("/profile").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;b&gt;bold&lt;/b&gt;" in html
