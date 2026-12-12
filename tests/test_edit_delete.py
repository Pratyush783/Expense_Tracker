from datetime import date

import pytest

import app as app_module
from database.db import get_db
from tests.test_profile import add_expenses, client, signup  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(app_module, "today_ist", lambda: date(2026, 12, 15))


def all_expenses():
    conn = get_db()
    rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM expenses")}
    conn.close()
    return rows


@pytest.fixture
def two_users(client):
    """Bob owns expense 1; Asha (logged in at the end) owns expense 2."""
    bob = signup(client, name="Bob", email="bob@example.com")
    add_expenses(bob, [(999, "Shopping", "2026-12-01", "Bob's TV")])
    client.get("/logout")
    asha = signup(client)
    add_expenses(asha, [(1234.5, "Food", "2026-12-05", "Dinner")])
    return client


VALID = {"amount": "500", "category": "Bills", "date": "2026-12-06", "description": "Electricity"}


# ---- Step 8: edit ------------------------------------------------------- #

def test_edit_requires_login(client):
    assert client.get("/expenses/1/edit").headers["Location"].endswith("/login")
    assert client.post("/expenses/1/edit", data=VALID).headers["Location"].endswith("/login")


def test_edit_form_is_prefilled(two_users):
    html = two_users.get("/expenses/2/edit").get_data(as_text=True)
    assert "Edit expense" in html and "Save changes" in html
    assert 'value="1234.5"' in html
    assert '<option value="Food" selected>' in html
    assert 'value="2026-12-05"' in html and 'value="Dinner"' in html
    assert 'action="/expenses/2/edit"' in html
    assert "/expenses/2/delete" in html


def test_edit_saves_changes(two_users):
    resp = two_users.post("/expenses/2/edit", data=VALID)
    assert resp.headers["Location"].endswith("/profile")
    e = all_expenses()[2]
    assert (e["amount"], e["category"], e["date"], e["description"]) == (
        500, "Bills", "2026-12-06", "Electricity")


def test_edit_validation_error_keeps_input_and_changes_nothing(two_users):
    resp = two_users.post("/expenses/2/edit", data={**VALID, "amount": "0"})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "more than ₹0" in html
    assert 'value="Electricity"' in html and "Save changes" in html
    assert all_expenses()[2]["amount"] == 1234.5


def test_cannot_edit_someone_elses_expense(two_users):
    assert two_users.get("/expenses/1/edit").status_code == 404
    assert two_users.post("/expenses/1/edit", data=VALID).status_code == 404
    assert all_expenses()[1]["description"] == "Bob's TV"


def test_edit_missing_expense_404(two_users):
    assert two_users.get("/expenses/999/edit").status_code == 404


def test_profile_has_edit_links(two_users):
    html = two_users.get("/profile").get_data(as_text=True)
    assert 'href="/expenses/2/edit"' in html
    assert 'href="/expenses/1/edit"' not in html


def test_add_form_has_no_delete_link(two_users):
    html = two_users.get("/expenses/add").get_data(as_text=True)
    assert "Delete this expense" not in html and 'action="/expenses/add"' in html


# ---- Step 9: delete ----------------------------------------------------- #

def test_delete_requires_login(client):
    assert client.get("/expenses/1/delete").headers["Location"].endswith("/login")
    assert client.post("/expenses/1/delete").headers["Location"].endswith("/login")


def test_get_shows_confirmation_and_does_not_delete(two_users):
    html = two_users.get("/expenses/2/delete").get_data(as_text=True)
    assert "Delete this expense?" in html and "₹1,234.50" in html and "Dinner" in html
    assert 'method="POST" action="/expenses/2/delete"' in html
    assert 2 in all_expenses()


def test_post_deletes(two_users):
    resp = two_users.post("/expenses/2/delete")
    assert resp.headers["Location"].endswith("/profile")
    assert set(all_expenses()) == {1}
    assert "Dinner" not in two_users.get("/profile").get_data(as_text=True)


def test_cannot_delete_someone_elses_expense(two_users):
    assert two_users.get("/expenses/1/delete").status_code == 404
    assert two_users.post("/expenses/1/delete").status_code == 404
    assert set(all_expenses()) == {1, 2}


def test_delete_twice_404(two_users):
    two_users.post("/expenses/2/delete")
    assert two_users.post("/expenses/2/delete").status_code == 404
