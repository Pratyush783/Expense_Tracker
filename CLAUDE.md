# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project context

"Spendly" — a Flask expense tracker built as a **guided, step-by-step teaching project**. Much of the codebase is intentionally unimplemented: `database/db.py` is a comment-only stub, several routes in `app.py` return placeholder strings labeled "coming in Step N", and `static/js/main.js` is empty by design.

Treat these stubs as the assignment, not as bugs. The step numbering referenced in the code:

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
- **Forms POST to hardcoded paths** (e.g. `action="/register"`), while links use `url_for`. Routes currently only declare GET — adding `methods=["GET", "POST"]` is part of implementing auth.
- `werkzeug.security`'s `generate_password_hash` / `check_password_hash` is the intended hashing path (Werkzeug is already a pinned dependency).

## Conventions

- Dependencies are **exactly pinned** in `requirements.txt`; keep them pinned when adding.
- `app.py` uses banner comments (`# ---- #`) to separate implemented routes from placeholder ones. Move a route out of the placeholder section as you implement it.
- Copy is India-oriented ("Track every rupee") — use ₹ for currency in UI text.
