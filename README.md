# Warehouse API (Django REST Framework)

Backend for the warehouse management take-home. The UI lives in a separate repository,
https://github.com/aishwaryadhanawade/warehouse-ui ; its README (project overview, design and AI-usage docs) is the
primary documentation. This file covers running the API.

## Runtime
- Python **3.12+** (developed and tested on 3.14.4), Django 6.0, DRF.
- SQLite locally (`SQLITE_PATH`), Postgres when `DATABASE_URL` is set (hosted).

## Quick start
```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# demo account passwords (placeholders - choose your own, 10+ chars)
export EVAL_ADMIN_PASSWORD=...  EVAL_AUDITOR_PASSWORD=...  EVAL_TECHNICIAN_PASSWORD=...
export SQLITE_PATH=./db.sqlite3  CORS_ALLOWED_ORIGINS=http://127.0.0.1:3000

python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
python manage.py test           # 32 unit/API tests
```
Readiness probe: `GET /health/` (no auth, checks the DB).

## Environment variables
| Variable | Purpose | Default |
|---|---|---|
| `SQLITE_PATH` | SQLite file path | `./db.sqlite3` |
| `DATABASE_URL` | Postgres URL (overrides SQLite) | unset |
| `SECRET_KEY` | Django secret. **Set it when hosting** | insecure dev key |
| `DEBUG` | `true`/`false` | `false` |
| `DJANGO_ALLOWED_HOSTS` | comma-separated hosts | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | comma-separated UI origins | none |
| `LOGIN_RATE_LIMIT` | login throttle | `60/min` |
| `SESSION_TOKEN_TTL_HOURS` | lifetime of one login's token | `168` (7 days) |
| `EVAL_{ADMIN,AUDITOR,TECHNICIAN}_PASSWORD` | demo passwords (required by `seed_demo`) | - |
| `EVAL_{ADMIN,AUDITOR,TECHNICIAN}_USERNAME` | demo usernames | `demo_admin` / `demo_auditor` / `demo_technician` |

## Seeding
`python manage.py seed_demo` is idempotent: it creates the 25 locations and shuttle `SH-01` if missing,
creates/updates only the three demo accounts (re-applying their password and role), adds 8 sample pallets
**only if the warehouse has no pallets at all**, and inserts 6 days of fixed occupancy history
(`5, 7, 9, 8, 10, 9` occupied, oldest first) without overwriting existing days. It never deletes data.
`python manage.py snapshot_occupancy` stores today's end-of-day snapshot (schedule daily at 23:59 UTC).

## Sessions
Every successful login creates its own token (`SessionToken` table), so a user can be signed in on several devices
and signing out (`POST /api/auth/logout/`) ends only that one session. Tokens expire after
`SESSION_TOKEN_TTL_HOURS`. Deactivating a user or resetting their password deletes all of that user's tokens.

## API summary
All JSON; auth header `Authorization: Token <key>`. Errors: `{"detail": "...", "errors": {field: [msgs]}}`
with 400 validation, 401 unauthenticated, 403 wrong role, 404, 409 state conflict.

| Endpoint | Roles |
|---|---|
| `POST /api/auth/login/`, `GET /api/auth/me/`, `POST /api/auth/logout/` | any |
| `GET /api/locations/`, `GET /api/locations/<code>/`, `GET /api/pallets/[?status=&search=]`, `GET /api/pallets/<id>/`, `GET /api/shuttle/` | any logged-in |
| `POST /api/pallets/load/`, `POST /api/locations/<code>/unload/` | technician, admin |
| `GET /api/dashboard/summary/`, `GET /api/dashboard/history/?days=7` | auditor, admin |
| `GET/POST /api/users/`, `PATCH /api/users/<id>/`, `POST /api/users/<id>/reset-password/` | admin |

## Local vs hosted
Same code. Hosted uses Postgres (`DATABASE_URL`) because free app disks are ephemeral; row locks
(`select_for_update`) are real on Postgres and a no-op on SQLite, where writers are serialised anyway. The
partial unique constraints enforce one active pallet per location on both. Free-tier hosts may sleep, so the
first request can be slow.
