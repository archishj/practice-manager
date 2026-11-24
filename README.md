# Practice Manager

Practice management for a solo mental-health practice: scheduling, encrypted
session notes, invoicing, payment tracking, and resource management.

The full build plan lives in [`docs/plan.md`](docs/plan.md) (phases 0–7,
domain model, HIPAA posture, verification gates).

**Status: Phase 0 (Foundation) complete.** Auth/RBAC arrives in Phase 1.

## Privacy ground rules (read before entering any real client data)

- **Synthetic data only for now.** `seed_demo` creates fake data; nothing in
  dev/staging should ever touch real client records (plan §3 checklist).
- `.secrets/`, `media_private/`, and `.env` are gitignored on purpose — never
  commit them.
- Before real client records are entered, the plan §3 "before real data"
  checklist must be completed and signed off (MFA, audit verification,
  backup/restore drill, signed BAA with the hosting provider).

## Prerequisites

- Python 3.12+ (local dev; Docker image pins 3.12)
- Node.js 20+ (22 recommended)
- Docker Desktop (for Postgres and the production-like stack)
- Git

## Local development

```powershell
# 1) Database (Postgres via compose; nothing else needs to run in Docker)
docker compose up -d --wait db

# 2) Backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements\dev.txt
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py seed_demo
.venv\Scripts\python.exe manage.py runserver     # http://localhost:8000

# 3) Frontend (separate terminal)
cd apps\web
npm.cmd install
npm.cmd run dev                                # http://localhost:5173 (proxies /api)
```

Seeded owner login: `owner` / `practice-dev-1` (local dev only — change it).
The Django admin is at `/admin` (owner account only, per plan §3).

## Production-like local mode (whole stack in Docker)

```powershell
docker compose up -d --build --wait
# App:      http://localhost:8080   (nginx)
# Direct:   http://localhost:8000   (gunicorn)
# Seed it:  docker compose exec web python manage.py seed_demo
```

Before deploying anywhere real: set a strong `SECRET_KEY` in `.env`, real
`ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS`, and complete the plan §3 checklist.

## Tests & lint

```powershell
.venv\Scripts\ruff.exe check .
.venv\Scripts\python.exe -m pytest
cd apps\web ; npm.cmd run lint ; npm.cmd run build
```

CI (`.github/workflows/ci.yml`) runs the same gates on push: ruff,
pip-audit, Django checks, migration-drift check, pytest, eslint, tsc+vite build.

## Project layout

```
config/        Django settings (base/dev/prod), urls, wsgi/asgi
core/          shared kernel: Organization, audit-ready seams, events,
               money utils, KeyProvider & PrivateMediaStorage, seed_demo
accounts/      staff, roles, MFA                (Phase 1)
audit/         append-only AuditLog + service    (Phase 1)
clients/       clients, consent, documents      (Phase 2)
resources/     rooms/equipment, availability    (Phase 3)
scheduling/    appointments, recurrence, buffers (Phase 3)
notes/         encrypted session notes, signing  (Phase 4)
billing/       invoices, packages, ledger       (Phases 5–6)
apps/web/      React + Vite SPA
nginx/         local reverse-proxy config
```

## Background jobs

`django-q2` uses the ORM as its broker (no Redis). A worker runs with:

```powershell
.venv\Scripts\python.exe manage.py qcluster
```

(Nothing needs a worker until Phase 3 recurrence materialization; the
scheduler is wired from day one so later phases are purely additive.)
