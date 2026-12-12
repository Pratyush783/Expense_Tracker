import re

import pytest

from app import app as flask_app
from database.db import get_db, init_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    init_db()
    monkeypatch.setitem(flask_app.config, "TESTING", True)
    monkeypatch.setitem(flask_app.config, "WTF_CSRF_ENABLED", True)
    with flask_app.test_client() as client:
        yield client


def token_from(client, path):
    html = client.get(path).get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


SIGNUP = {"name": "Asha", "email": "asha@example.com", "password": "secret123"}


def user_count():
    conn = get_db()
    n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    conn.close()
    return n


def test_post_without_token_is_rejected(client):
    resp = client.post("/register", data=SIGNUP)
    assert resp.status_code == 400
    assert user_count() == 0


def test_post_with_wrong_token_is_rejected(client):
    client.get("/register")
    resp = client.post("/register", data={**SIGNUP, "csrf_token": "forged"})
    assert resp.status_code == 400
    assert user_count() == 0


def test_post_with_valid_token_works(client):
    token = token_from(client, "/register")
    resp = client.post("/register", data={**SIGNUP, "csrf_token": token})
    assert resp.status_code == 302
    assert user_count() == 1


@pytest.mark.parametrize("path", ["/register", "/login"])
def test_auth_forms_include_token(client, path):
    assert 'name="csrf_token"' in client.get(path).get_data(as_text=True)


def test_expense_forms_and_delete_require_token(client):
    token = token_from(client, "/register")
    client.post("/register", data={**SIGNUP, "csrf_token": token})
    token = token_from(client, "/expenses/add")
    expense = {"amount": "100", "category": "Food", "date": "2026-12-01"}
    assert client.post("/expenses/add", data=expense).status_code == 400
    assert client.post("/expenses/add", data={**expense, "csrf_token": token}).status_code == 302

    conn = get_db()
    expense_id = conn.execute("SELECT id FROM expenses").fetchone()[0]
    conn.close()
    assert 'name="csrf_token"' in client.get(f"/expenses/{expense_id}/edit").get_data(as_text=True)
    assert client.post(f"/expenses/{expense_id}/delete").status_code == 400
    token = token_from(client, f"/expenses/{expense_id}/delete")
    assert client.post(f"/expenses/{expense_id}/delete", data={"csrf_token": token}).status_code == 302


def test_csrf_error_page_is_friendly(client):
    html = client.post("/register", data=SIGNUP).get_data(as_text=True)
    assert "Please try again" in html and "Spendly" in html


def test_404_page_is_friendly(client):
    resp = client.get("/no-such-page")
    assert resp.status_code == 404
    assert "Page not found" in resp.get_data(as_text=True)
