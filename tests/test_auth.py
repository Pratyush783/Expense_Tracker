import pytest

from app import app as flask_app
from database.db import get_db, init_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    init_db()
    flask_app.config["TESTING"] = True
    with flask_app.test_client() as client:
        yield client


def register(client, name="Asha Rao", email="asha@example.com", password="secret123"):
    return client.post("/register", data={"name": name, "email": email, "password": password})


def test_register_creates_user_with_hashed_password_and_logs_in(client):
    resp = register(client)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/profile")

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE email = 'asha@example.com'").fetchone()
    conn.close()
    assert user["name"] == "Asha Rao"
    assert user["password_hash"] != "secret123"

    with client.session_transaction() as sess:
        assert sess["user_id"] == user["id"]


def test_register_normalises_email(client):
    register(client, email="  Asha@Example.COM ")
    conn = get_db()
    emails = [r["email"] for r in conn.execute("SELECT email FROM users")]
    conn.close()
    assert emails == ["asha@example.com"]


@pytest.mark.parametrize(
    "fields, message",
    [
        ({"name": "", "email": "a@x.com", "password": "secret123"}, "All fields are required."),
        ({"name": "A", "email": "not-an-email", "password": "secret123"}, "valid email"),
        ({"name": "A", "email": "a@x.com", "password": "short"}, "at least 8 characters"),
    ],
)
def test_register_validation_errors(client, fields, message):
    resp = client.post("/register", data=fields)
    assert resp.status_code == 200
    assert message in resp.get_data(as_text=True)


def test_register_duplicate_email_shows_error(client):
    register(client)
    client.get("/")  # keep the client usable after the redirect
    resp = register(client, name="Someone Else", email="ASHA@example.com")
    assert resp.status_code == 200
    assert "already exists" in resp.get_data(as_text=True)


def test_login_success(client):
    register(client)
    with client.session_transaction() as sess:
        sess.clear()
    resp = client.post("/login", data={"email": "Asha@example.com", "password": "secret123"})
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/profile")
    with client.session_transaction() as sess:
        assert sess["user_name"] == "Asha Rao"


@pytest.mark.parametrize(
    "email, password",
    [("asha@example.com", "wrongpass1"), ("nobody@example.com", "secret123")],
)
def test_login_failure_shows_generic_error(client, email, password):
    register(client)
    with client.session_transaction() as sess:
        sess.clear()
    resp = client.post("/login", data={"email": email, "password": password})
    assert resp.status_code == 200
    assert "Invalid email or password." in resp.get_data(as_text=True)
    with client.session_transaction() as sess:
        assert "user_id" not in sess


def test_get_pages_still_render(client):
    assert client.get("/register").status_code == 200
    assert client.get("/login").status_code == 200
