from datetime import date

import pytest
from werkzeug.datastructures import MultiDict

import app as app_module
from app import add_months, resolve_range
from tests.test_profile import add_expenses, client, signup  # noqa: F401  (fixture)


@pytest.fixture
def fixed_today(monkeypatch):
    def set_today(d):
        monkeypatch.setattr(app_module, "today_ist", lambda: d)
    set_today(date(2026, 12, 15))
    return set_today


def rr(**args):
    return resolve_range(MultiDict(args))


def test_add_months():
    assert add_months(date(2026, 12, 15), 1) == date(2027, 1, 1)
    assert add_months(date(2026, 1, 31), -1) == date(2025, 12, 1)
    assert add_months(date(2026, 3, 31), -5) == date(2025, 10, 1)


def test_presets(fixed_today):
    assert rr() == ("all", None, None, None)
    assert rr(range="bogus") == ("all", None, None, None)
    assert rr(range="this_month") == ("this_month", date(2026, 12, 1), date(2026, 12, 31), None)
    assert rr(range="last_month") == ("last_month", date(2026, 11, 1), date(2026, 11, 30), None)
    assert rr(range="last_30") == ("last_30", date(2026, 11, 16), date(2026, 12, 15), None)


def test_last_month_in_january_wraps_year(fixed_today):
    fixed_today(date(2027, 1, 10))
    assert rr(range="last_month") == ("last_month", date(2026, 12, 1), date(2026, 12, 31), None)


def test_custom_ranges(fixed_today):
    assert rr(range="custom", start="2026-11-01", end="2026-11-10") == (
        "custom", date(2026, 11, 1), date(2026, 11, 10), None)
    assert rr(range="custom", start="2026-11-01") == ("custom", date(2026, 11, 1), None, None)
    assert rr(range="custom") == ("all", None, None, None)
    assert rr(range="custom", start="nonsense")[3] == "Please enter valid dates."
    assert "on or before" in rr(range="custom", start="2026-12-10", end="2026-12-01")[3]


@pytest.fixture
def user_with_expenses(client, fixed_today):
    uid = signup(client)
    add_expenses(uid, [
        (1000, "Bills", "2026-10-20", "October rent"),
        (500, "Food", "2026-11-05", "November dinner"),
        (200, "Transport", "2026-12-02", "December cab"),
        (300, "Food", "2026-12-10", "December lunch"),
    ])
    return client


def test_this_month_filter(user_with_expenses):
    html = user_with_expenses.get("/profile?range=this_month").get_data(as_text=True)
    assert "₹500" in html and ">2<" in html
    assert "December cab" in html and "November dinner" not in html
    assert 'filter-pill active">This month' in html


def test_custom_filter(user_with_expenses):
    html = user_with_expenses.get(
        "/profile?range=custom&start=2026-10-01&end=2026-11-30").get_data(as_text=True)
    assert "October rent" in html and "November dinner" in html and "December cab" not in html and "December lunch" not in html
    assert "₹1,500" in html
    assert "01 Oct 2026 – 30 Nov 2026" in html
    assert 'value="2026-10-01"' in html


def test_period_with_no_expenses(user_with_expenses):
    html = user_with_expenses.get(
        "/profile?range=custom&start=2025-01-01&end=2025-01-31").get_data(as_text=True)
    assert "No expenses in this period" in html
    assert "No expenses yet" not in html


def test_invalid_range_shows_error_and_all_time(user_with_expenses):
    html = user_with_expenses.get(
        "/profile?range=custom&start=2026-12-10&end=2026-12-01").get_data(as_text=True)
    assert "on or before" in html
    assert "₹2,000" in html  # all-time total


def test_list_is_capped_at_100_with_note(client, fixed_today):
    uid = signup(client)
    add_expenses(uid, [(10, "Food", "2026-12-01", f"item {i}") for i in range(105)])
    html = client.get("/profile").get_data(as_text=True)
    assert html.count('<td class="nowrap">') == 100
    assert "Showing the latest 100 of 105" in html
