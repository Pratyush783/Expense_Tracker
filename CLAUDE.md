# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project context

"Spendly" — a Flask expense tracker built as a **guided, step-by-step teaching project**. Steps 1–9 below are all implemented; `static/js/main.js` is still empty by design (every page works without JavaScript).

The step numbering used in commits and code:

| Step | Scope |
|---|---|
| 1 | `database/db.py` — `get_db()`, `init_db()`, `seed_db()` |
| 2 | `/register` and `/login` POST handlers |
| 3 | `/logout` |
| 4 | `/profile` |
| 5 | Date-range filter on `/profile` (presets + custom from/to) |
| 6 | Monthly summary on `/profile` (last 6 months, click to filter) |
| 7 | `/expenses/add` |
| 8 | `/expenses/<id>/edit` |
| 9 | `/expenses/<id>/delete` |

Implement only the step being asked about; don't opportunistically fill in later steps.

## Commands

The venv is **not** auto-activated and shell state does not persist between tool calls — always invoke the venv binaries by path:

```bash
venv/bin/python3 app.py                    # run dev server (debug on, port 5001)
venv/bin/pip install -r requirements.txt   # install deps
venv/bin/pytest                            # run all tests
venv/bin/pytest tests/test_x.py::test_name # run a single test
```

Note the port is **5001**, not Flask's default 5000 (macOS AirPlay occupies 5000).

## Architecture

Single-module Flask app — no blueprints, no app factory, no ORM. `app.py` holds every route and calls `render_template` directly.

- **`database/` is a package** (`__init__.py` present) so routes import as `from database.db import get_db`. Per the stub's contract, `get_db()` must return a SQLite connection with `row_factory` set and foreign keys enabled; `init_db()` uses `CREATE TABLE IF NOT EXISTS`. The DB file is `expense_tracker.db` at the repo root (gitignored).
- **Templates** all extend `base.html`, which owns the nav, footer, Google Fonts links, and the `title` / `head` / `content` / `scripts` blocks. New pages should extend it rather than emit their own `<html>`.
- **Form error convention:** auth templates render `{% if error %}<div class="auth-error">{{ error }}</div>{% endif %}`. POST handlers should re-render the template with `error=...` rather than flashing or redirecting.
- **Forms POST to their own route.** The auth forms use hardcoded paths (e.g. `action="/register"`); the expense forms use `url_for` because the edit URL contains the expense id.
- **Expense routes** use the `login_required` decorator, validate input with `parse_expense_form()`, and load records with `get_own_expense()`, which 404s for other users' expenses. Deleting is POST-only; a GET to `/expenses/<id>/delete` just shows a confirmation page.
- **Dates use IST** via `today_ist()`, not the server clock (Azure runs in UTC). Tests pin it with `monkeypatch.setattr(app, "today_ist", ...)`.
- **Config comes from environment variables:** `DATABASE_PATH` (default: `expense_tracker.db` at the repo root) and `SECRET_KEY` (random per process if unset, which logs everyone out on restart).
- **Password reset emails** need `APP_BASE_URL` (reset links are built from it, never from the Host header) and SMTP settings `MAIL_SERVER`, `MAIL_PORT` (587 STARTTLS or 465 SSL), `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_FROM`. Without `MAIL_SERVER` the dev server prints the email to the terminal.
- **CSRF:** every POST form must include `<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">`. Test fixtures set `WTF_CSRF_ENABLED = False`; `tests/test_csrf.py` turns it back on.
- `werkzeug.security`'s `generate_password_hash` / `check_password_hash` is the intended hashing path (Werkzeug is already a pinned dependency).

## Conventions

- Dependencies are **exactly pinned** in `requirements.txt`; keep them pinned when adding.
- `app.py` uses banner comments (`# ---- #`) to group code: date helpers, expense helpers, template filters, routes.
- Copy is India-oriented ("Track every rupee") — use ₹ for currency in UI text.
