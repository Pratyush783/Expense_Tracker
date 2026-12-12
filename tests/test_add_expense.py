from datetime import date

import pytest

import app as app_module
from database.db import get_db
from tests.test_profile import client, signup  # noqa: F401  (fixture)

TODAY = date(2026, 12, 15)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(app_module, "today_ist", lambda: TODAY)


def expenses():
    conn = get_db()
    rows = [dict(r) for r in conn.execute(
        "SELECT user_id, amount, category, date, description FROM expenses ORDER BY id")]
    conn.close()
    return rows


def post(client, **overrides):
    data = {"amount": "450", "category": "Food", "date": "2026-12-10", "description": "Lunch"}
    data.update(overrides)
    return client.post("/expenses/add", data=data)


def test_requires_login(client):
    assert client.get("/expenses/add").headers["Location"].endswith("/login")
    resp = post(client)
    assert resp.headers["Location"].endswith("/login")
    assert expenses() == []


def test_form_defaults_to_today_and_lists_categories(client):
    signup(client)
    html = client.get("/expenses/add").get_data(as_text=True)
    assert 'value="2026-12-15"' in html and 'max="2026-12-15"' in html
    for c in app_module.CATEGORIES:
        assert f'<option value="{c}"' in html


def test_add_expense_success(client):
    uid = signup(client)
    resp = post(client, amount="1,234.50", description="  Dinner  ")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/profile")
    assert expenses() == [{"user_id": uid, "amount": 1234.5, "category": "Food",
                           "date": "2026-12-10", "description": "Dinner"}]
    html = client.get("/profile").get_data(as_text=True)
    assert "Dinner" in html and "₹1,234.50" in html


def test_empty_description_stored_as_null(client):
    signup(client)
    post(client, description="   ")
    assert expenses()[0]["description"] is None


def test_today_is_allowed(client):
    signup(client)
    assert post(client, date="2026-12-15").status_code == 302


@pytest.mark.parametrize("overrides, message", [
    ({"amount": ""}, "as a number"),
    ({"amount": "abc"}, "as a number"),
    ({"amount": "0"}, "more than ₹0"),
    ({"amount": "-5"}, "more than ₹0"),
    ({"amount": "NaN"}, "more than ₹0"),
    ({"amount": "Infinity"}, "more than ₹0"),
    ({"amount": "10000000.01"}, "₹1,00,00,000"),
    ({"amount": "10.555"}, "2 decimal places"),
    ({"category": "Bribes"}, "choose a category"),
    ({"category": ""}, "choose a category"),
    ({"date": ""}, "valid date"),
    ({"date": "2026-02-30"}, "valid date"),
    ({"date": "2026-12-16"}, "future"),
    ({"date": "1999-12-31"}, "2000 or later"),
    ({"description": "x" * 201}, "at most 200"),
])
def test_validation_errors(client, overrides, message):
    signup(client)
    resp = post(client, **overrides)
    assert resp.status_code == 200
    assert message in resp.get_data(as_text=True)
    assert expenses() == []


def test_error_keeps_entered_values(client):
    signup(client)
    html = post(client, amount="-5", category="Bills", date="2026-12-01",
                description="Electricity").get_data(as_text=True)
    assert 'value="-5"' in html
    assert '<option value="Bills" selected>' in html
    assert 'value="2026-12-01"' in html
    assert 'value="Electricity"' in html


def test_cannot_add_for_another_user(client):
    other = signup(client, name="Other", email="other@example.com")
    client.get("/logout")
    me = signup(client)
    client.post("/expenses/add", data={"amount": "10", "category": "Food",
                                       "date": "2026-12-01", "user_id": str(other)})
    assert [e["user_id"] for e in expenses()] == [me]


def test_deleted_account_is_logged_out(client):
    signup(client)
    conn = get_db()
    conn.execute("DELETE FROM users")
    conn.commit()
    conn.close()
    resp = post(client)
    assert resp.headers["Location"].endswith("/login")
    with client.session_transaction() as sess:
        assert "user_id" not in sess
