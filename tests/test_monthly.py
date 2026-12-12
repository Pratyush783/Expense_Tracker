from datetime import date

import pytest

import app as app_module
from app import monthly_summary
from database.db import get_db
from tests.test_profile import add_expenses, client, signup  # noqa: F401  (fixture)


@pytest.fixture
def today(monkeypatch):
    d = date(2026, 12, 15)
    monkeypatch.setattr(app_module, "today_ist", lambda: d)
    return d


def summary_for(uid, today):
    conn = get_db()
    try:
        return monthly_summary(conn, uid, today)
    finally:
        conn.close()


def test_summary_months_totals_and_change(client, today):
    uid = signup(client)
    add_expenses(uid, [
        (999, "Food", "2026-06-30", "too old: outside the 6 months"),
        (400, "Food", "2026-07-01", "first month"),
        (1000, "Bills", "2026-11-10", "last month"),
        (500, "Food", "2026-12-02", "this month"),
        (700, "Food", "2026-12-31", "later this month"),
        (50, "Food", "2027-01-01", "next month: excluded"),
    ])
    s = summary_for(uid, today)
    months = s["months"]
    assert [m["start"] for m in months] == [date(2026, m, 1) for m in range(7, 13)]
    assert months[-1]["end"] == date(2026, 12, 31)
    assert [m["total"] for m in months] == [400, 0, 0, 0, 1000, 1200]
    assert months[-1]["pct"] == 100 and months[1]["pct"] == 0
    assert s["average"] == pytest.approx(2600 / 6)
    assert s["change"] == 20  # 1200 vs 1000


def test_change_is_none_when_last_month_empty(client, today):
    uid = signup(client)
    add_expenses(uid, [(300, "Food", "2026-12-01", "x")])
    assert summary_for(uid, today)["change"] is None


def test_summary_spans_year_boundary(client, monkeypatch):
    monkeypatch.setattr(app_module, "today_ist", lambda: date(2027, 2, 3))
    uid = signup(client)
    add_expenses(uid, [(100, "Food", "2026-09-15", "x")])
    s = summary_for(uid, date(2027, 2, 3))
    assert [m["start"] for m in s["months"]][0] == date(2026, 9, 1)
    assert s["months"][0]["total"] == 100


def test_chart_on_profile_and_month_links(client, today):
    uid = signup(client)
    add_expenses(uid, [
        (1000, "Bills", "2026-11-10", "November bill"),
        (1200, "Food", "2026-12-02", "December food"),
    ])
    html = client.get("/profile").get_data(as_text=True)
    assert "Last 6 months" in html
    assert "↑20%" in html
    assert "range=custom&amp;start=2026-11-01&amp;end=2026-11-30" in html

    html = client.get("/profile?range=custom&start=2026-11-01&end=2026-11-30").get_data(as_text=True)
    assert 'month-col active' in html
    assert "November bill" in html and "December food" not in html


def test_no_chart_for_new_user(client, today):
    signup(client)
    html = client.get("/profile").get_data(as_text=True)
    assert "Last 6 months" not in html
