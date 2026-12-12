import os
import secrets
import smtplib
import sqlite3
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from functools import wraps

from flask import Flask, abort, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from database.db import get_db, init_db, seed_db

app = Flask(__name__)
# Set SECRET_KEY in production. The random fallback is safe but logs everyone
# out whenever the app restarts.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Send the session cookie over HTTPS only in production (the dev server is plain HTTP).
app.config["SESSION_COOKIE_SECURE"] = bool(os.environ.get("WEBSITE_SITE_NAME"))
# Every POST form must carry a valid {{ csrf_token() }}.
# Tokens stay valid for the whole login session instead of expiring after an hour.
app.config["WTF_CSRF_TIME_LIMIT"] = None
csrf = CSRFProtect(app)


@app.errorhandler(CSRFError)
def csrf_error(e):
    return render_template(
        "error.html",
        title="Please try again",
        message="This form expired or came from another site. Go back, refresh the page and resubmit.",
    ), 400


@app.errorhandler(404)
def not_found(e):
    return render_template(
        "error.html",
        title="Page not found",
        message="That page doesn't exist, or you don't have access to it.",
    ), 404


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


# ------------------------------------------------------------------ #
# Expenses                                                            #
# ------------------------------------------------------------------ #

CATEGORIES = [
    "Food", "Transport", "Bills", "Shopping",
    "Entertainment", "Health", "Education", "Other",
]
MAX_AMOUNT = Decimal("10000000")  # ₹1 crore
MAX_DESCRIPTION = 200


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def parse_expense_form(form):
    """Validate an expense form. Returns (values, error); values is None on error."""
    raw_amount = form.get("amount", "").strip().replace(",", "")
    category = form.get("category", "")
    raw_date = form.get("date", "").strip()
    description = form.get("description", "").strip()

    try:
        amount = Decimal(raw_amount)
    except InvalidOperation:
        return None, "Please enter the amount as a number, e.g. 450 or 99.50."
    if not amount.is_finite() or amount <= 0:
        return None, "The amount must be more than ₹0."
    if amount > MAX_AMOUNT:
        return None, "The amount can't be more than ₹1,00,00,000."
    if amount != amount.quantize(Decimal("0.01")):
        return None, "The amount can have at most 2 decimal places."

    if category not in CATEGORIES:
        return None, "Please choose a category."

    try:
        spent_on = date.fromisoformat(raw_date)
    except ValueError:
        return None, "Please enter a valid date."
    if spent_on > today_ist():
        return None, "The date can't be in the future."
    if spent_on.year < 2000:
        return None, "The date must be in the year 2000 or later."

    if len(description) > MAX_DESCRIPTION:
        return None, f"The description can be at most {MAX_DESCRIPTION} characters."

    return {
        "amount": float(amount),
        "category": category,
        "date": spent_on.isoformat(),
        "description": description or None,
    }, None


def get_own_expense(conn, expense_id):
    """Fetch an expense belonging to the logged-in user, or 404.

    Other users' expenses also 404, so their existence isn't revealed.
    """
    expense = conn.execute(
        "SELECT id, amount, category, date, description FROM expenses"
        " WHERE id = ? AND user_id = ?",
        (expense_id, session["user_id"]),
    ).fetchone()
    if expense is None:
        abort(404)
    return expense


def amount_for_input(amount):
    """1234.5 -> '1234.5', 450.0 -> '450' (for pre-filling the amount field)."""
    return f"{amount:.2f}".rstrip("0").rstrip(".")


# ------------------------------------------------------------------ #
# Password reset                                                      #
# ------------------------------------------------------------------ #

RESET_TOKEN_MAX_AGE = 60 * 60  # 1 hour


def _reset_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="password-reset")


def make_reset_token(user):
    # Including part of the current hash makes the link stop working once the
    # password changes, so each link can only be used once.
    return _reset_serializer().dumps({"uid": user["id"], "h": user["password_hash"][-16:]})


def user_from_reset_token(conn, token):
    """Return the user for a valid token, or None if it's invalid, expired or used."""
    try:
        data = _reset_serializer().loads(token, max_age=RESET_TOKEN_MAX_AGE)
    except (SignatureExpired, BadSignature):
        return None
    user = conn.execute(
        "SELECT id, name, password_hash FROM users WHERE id = ?", (data.get("uid"),)
    ).fetchone()
    if user is None or user["password_hash"][-16:] != data.get("h"):
        return None
    return user


def external_url(endpoint, **values):
    """Absolute URL for emails. Uses APP_BASE_URL, never the request's Host header,
    so a forged Host can't make reset emails point at another site."""
    base = os.environ.get("APP_BASE_URL", "").rstrip("/")
    if not base:
        if not app.debug and not app.testing:
            raise RuntimeError("APP_BASE_URL must be set to send emails in production")
        base = request.host_url.rstrip("/")
    return base + url_for(endpoint, **values)


def send_email(to, subject, body):
    """Send a plain-text email via SMTP (MAIL_* env vars). Returns True if sent."""
    server = os.environ.get("MAIL_SERVER")
    if not server:
        if app.debug:
            print(f"\n--- Email to {to} (MAIL_SERVER not set) ---\n{subject}\n\n{body}\n---\n", flush=True)
        else:
            app.logger.error("MAIL_SERVER is not set; could not send %r", subject)
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("MAIL_FROM") or os.environ.get("MAIL_USERNAME")
    msg["To"] = to
    msg.set_content(body)

    port = int(os.environ.get("MAIL_PORT", "587"))
    try:
        if port == 465:
            smtp = smtplib.SMTP_SSL(server, port, timeout=15)
        else:
            smtp = smtplib.SMTP(server, port, timeout=15)
            smtp.starttls()
        with smtp:
            if os.environ.get("MAIL_USERNAME"):
                smtp.login(os.environ["MAIL_USERNAME"], os.environ.get("MAIL_PASSWORD", ""))
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException):
        app.logger.exception("Sending email %r failed", subject)
        return False
    return True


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
        if session.get("user_id"):
            return redirect(url_for("profile"))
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
        if session.get("user_id"):
            return redirect(url_for("profile"))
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


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "GET":
        return render_template("forgot_password.html")

    email = request.form.get("email", "").strip().lower()
    conn = get_db()
    try:
        user = conn.execute(
            "SELECT id, name, email, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
    finally:
        conn.close()

    if user is not None:
        try:
            link = external_url("reset_password", token=make_reset_token(user))
        except RuntimeError:
            app.logger.exception("Cannot build password reset link")
            return render_template("forgot_password.html", sent=True)
        send_email(
            user["email"],
            "Reset your Spendly password",
            f"Hi {user['name']},\n\n"
            f"Someone (hopefully you) asked to reset your Spendly password.\n"
            f"Open this link within 1 hour to choose a new one:\n\n{link}\n\n"
            f"If you didn't ask for this, you can ignore this email; "
            f"your password won't change.\n\n— Spendly",
        )

    # Same response whether or not the account exists, so the form can't be
    # used to find out who has an account.
    return render_template("forgot_password.html", sent=True)


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    conn = get_db()
    try:
        user = user_from_reset_token(conn, token)
        if user is None:
            return render_template("reset_password.html", invalid=True), 400

        if request.method == "GET":
            return render_template("reset_password.html")

        password = request.form.get("password", "")
        if len(password) < 8:
            return render_template(
                "reset_password.html", error="Password must be at least 8 characters."
            )
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (generate_password_hash(password, method="pbkdf2:sha256"), user["id"]),
        )
        conn.commit()
    finally:
        conn.close()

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
            f"SELECT id, date, description, category, amount FROM expenses"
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


@app.route("/expenses/add", methods=["GET", "POST"])
@login_required
def add_expense():
    today = today_ist().isoformat()
    if request.method == "GET":
        return render_template(
            "expense_form.html", form={"date": today}, categories=CATEGORIES, today=today,
            expense_id=None,
        )

    values, error = parse_expense_form(request.form)
    if error:
        return render_template(
            "expense_form.html", form=request.form, categories=CATEGORIES,
            today=today, error=error, expense_id=None,
        )

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO expenses (user_id, amount, category, date, description)"
            " VALUES (?, ?, ?, ?, ?)",
            (session["user_id"], values["amount"], values["category"],
             values["date"], values["description"]),
        )
        conn.commit()
    except sqlite3.IntegrityError:  # the account no longer exists
        session.clear()
        return redirect(url_for("login"))
    finally:
        conn.close()

    return redirect(url_for("profile"))


@app.route("/expenses/<int:id>/edit", methods=["GET", "POST"])
@login_required
def edit_expense(id):
    today = today_ist().isoformat()
    conn = get_db()
    try:
        expense = get_own_expense(conn, id)

        if request.method == "GET":
            form = {
                "amount": amount_for_input(expense["amount"]),
                "category": expense["category"],
                "date": expense["date"],
                "description": expense["description"] or "",
            }
            return render_template(
                "expense_form.html", form=form, categories=CATEGORIES,
                today=today, expense_id=id,
            )

        values, error = parse_expense_form(request.form)
        if error:
            return render_template(
                "expense_form.html", form=request.form, categories=CATEGORIES,
                today=today, error=error, expense_id=id,
            )

        conn.execute(
            "UPDATE expenses SET amount = ?, category = ?, date = ?, description = ?"
            " WHERE id = ? AND user_id = ?",
            (values["amount"], values["category"], values["date"],
             values["description"], id, session["user_id"]),
        )
        conn.commit()
    finally:
        conn.close()

    return redirect(url_for("profile"))


@app.route("/expenses/<int:id>/delete", methods=["GET", "POST"])
@login_required
def delete_expense(id):
    conn = get_db()
    try:
        expense = get_own_expense(conn, id)

        # GET only shows a confirmation page; deleting requires the form's POST.
        if request.method == "GET":
            return render_template("delete_expense.html", expense=expense)

        conn.execute(
            "DELETE FROM expenses WHERE id = ? AND user_id = ?", (id, session["user_id"])
        )
        conn.commit()
    finally:
        conn.close()

    return redirect(url_for("profile"))


if __name__ == "__main__":
    # Demo data only for the local dev server, never in production.
    seed_db()
    app.run(debug=True, port=5001)
