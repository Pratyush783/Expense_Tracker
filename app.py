import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone

from flask import Flask, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database.db import get_db, init_db, seed_db

app = Flask(__name__)
# Set SECRET_KEY in production. The random fallback is safe but logs everyone
# out whenever the app restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)


# ------------------------------------------------------------------ #
# Template filters                                                    #
# ------------------------------------------------------------------ #

# ------------------------------------------------------------------ #
# Dates and ranges                                                    #
# ------------------------------------------------------------------ #

# Spendly's users are in India; use IST (no daylight saving) for "today".
IST = timezone(timedelta(hours=5, minutes=30))

RANGE_LABELS = {
    "all": "All time",
    "this_month": "This month",
    "last_month": "Last month",
    "last_30": "Last 30 days",
    "custom": "Custom",
}


def today_ist():
    return datetime.now(IST).date()


def add_months(d, n):
    """First day of the month n months after (or before, if negative) d's month."""
    years, month0 = divmod(d.month - 1 + n, 12)
    return date(d.year + years, month0 + 1, 1)


def resolve_range(args):
    """Turn query args into (range_key, start, end, error). start/end may be None."""
    key = args.get("range", "all")
    today = today_ist()
    month_start = today.replace(day=1)

    if key == "this_month":
        return key, month_start, add_months(today, 1) - timedelta(days=1), None
    if key == "last_month":
        return key, add_months(today, -1), month_start - timedelta(days=1), None
    if key == "last_30":
        return key, today - timedelta(days=29), today, None
    if key == "custom":
        try:
            start = date.fromisoformat(args["start"]) if args.get("start") else None
            end = date.fromisoformat(args["end"]) if args.get("end") else None
        except ValueError:
            return "all", None, None, "Please enter valid dates."
        if start and end and start > end:
            return "all", None, None, "The start date must be on or before the end date."
        if not start and not end:
            return "all", None, None, None
        return key, start, end, None
    return "all", None, None, None


def monthly_summary(conn, user_id, today, months=6):
    """Totals for the last `months` calendar months (oldest first), including empty ones."""
    first = add_months(today, -(months - 1))
    rows = conn.execute(
        "SELECT substr(date, 1, 7) AS ym, SUM(amount) AS total FROM expenses"
        " WHERE user_id = ? AND date >= ? AND date < ? GROUP BY ym",
        (user_id, first.isoformat(), add_months(today, 1).isoformat()),
    ).fetchall()
    by_month = {r["ym"]: r["total"] for r in rows}

    result = []
    for i in range(months):
        start = add_months(first, i)
        result.append({
            "start": start,
            "end": add_months(start, 1) - timedelta(days=1),
            "total": by_month.get(start.strftime("%Y-%m"), 0),
        })
    peak = max(m["total"] for m in result)
    for m in result:
        m["pct"] = round(m["total"] / peak * 100, 1) if peak else 0

    this_month, last_month = result[-1]["total"], result[-2]["total"]
    change = round((this_month - last_month) / last_month * 100) if last_month else None
    return {
        "months": result,
        "average": sum(m["total"] for m in result) / months,
        "change": change,
    }


@app.template_filter("inr")
def format_inr(value):
    """Format a number as Indian rupees, e.g. 123456.5 -> '₹1,23,456.50'."""
    rupees, paise = f"{abs(float(value)):.2f}".split(".")
    if len(rupees) > 3:
        head, tail = rupees[:-3], rupees[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        rupees = ",".join(groups + [tail])
    sign = "-" if float(value) < 0 else ""
    return f"{sign}₹{rupees}" + ("" if paise == "00" else f".{paise}")


@app.template_filter("datefmt")
def format_date(value, fmt="%d %b %Y"):
    """Format a date, or an ISO date/datetime string, e.g. '2026-12-06' -> '06 Dec 2026'."""
    if isinstance(value, date):
        return value.strftime(fmt)
    return datetime.strptime(value[:10], "%Y-%m-%d").strftime(fmt)

# Create tables on startup (no-op if they already exist).
init_db()


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #

@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not name or not email or not password:
        return render_template("register.html", error="All fields are required.")
    if "@" not in email:
        return render_template("register.html", error="Please enter a valid email address.")
    if len(password) < 8:
        return render_template("register.html", error="Password must be at least 8 characters.")

    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, generate_password_hash(password, method="pbkdf2:sha256")),
        )
        conn.commit()
        user_id = cur.lastrowid
    except sqlite3.IntegrityError:
        return render_template("register.html", error="An account with this email already exists.")
    finally:
        conn.close()

    session.clear()
    session["user_id"] = user_id
    session["user_name"] = name
    return redirect(url_for("profile"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    conn = get_db()
    try:
        user = conn.execute(
            "SELECT id, name, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
    finally:
        conn.close()

    if user is None or not check_password_hash(user["password_hash"], password):
        return render_template("login.html", error="Invalid email or password.")

    session.clear()
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    return redirect(url_for("profile"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("landing"))


@app.route("/profile")
def profile():
    user_id = session.get("user_id")
    if not user_id:
        return redirect(url_for("login"))

    range_key, start, end, range_error = resolve_range(request.args)
    where, params = "user_id = ?", [user_id]
    if start:
        where += " AND date >= ?"
        params.append(start.isoformat())
    if end:
        where += " AND date <= ?"
        params.append(end.isoformat())

    conn = get_db()
    try:
        user = conn.execute(
            "SELECT name, email, created_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user is None:  # account no longer exists
            session.clear()
            return redirect(url_for("login"))

        has_any = conn.execute(
            "SELECT 1 FROM expenses WHERE user_id = ? LIMIT 1", (user_id,)
        ).fetchone() is not None
        totals = conn.execute(
            f"SELECT COUNT(*) AS count, COALESCE(SUM(amount), 0) AS total"
            f" FROM expenses WHERE {where}",
            params,
        ).fetchone()
        categories = conn.execute(
            f"SELECT category, SUM(amount) AS total FROM expenses WHERE {where}"
            f" GROUP BY category ORDER BY total DESC",
            params,
        ).fetchall()
        expenses = conn.execute(
            f"SELECT date, description, category, amount FROM expenses"
            f" WHERE {where} ORDER BY date DESC, id DESC LIMIT 100",
            params,
        ).fetchall()
        summary = monthly_summary(conn, user_id, today_ist()) if has_any else None
    finally:
        conn.close()

    return render_template(
        "profile.html",
        user=user,
        has_any=has_any,
        total=totals["total"],
        expense_count=totals["count"],
        categories=categories,
        expenses=expenses,
        range_key=range_key,
        range_labels=RANGE_LABELS,
        start=start,
        end=end,
        range_error=range_error,
        summary=summary,
    )


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/expenses/add")
def add_expense():
    return "Add expense — coming in Step 7"


@app.route("/expenses/<int:id>/edit")
def edit_expense(id):
    return "Edit expense — coming in Step 8"


@app.route("/expenses/<int:id>/delete")
def delete_expense(id):
    return "Delete expense — coming in Step 9"


if __name__ == "__main__":
    # Demo data only for the local dev server, never in production.
    seed_db()
    app.run(debug=True, port=5001)
