# Practice Manager

Practice management for a solo mental-health practice: scheduling, encrypted
session notes, invoicing, payment tracking, and resource management.

The full build plan lives in [`docs/plan.md`](docs/plan.md) (phases 0–7,
domain model, HIPAA posture, verification gates).

**Status: Phase 3.5 (Google Calendar) complete.** Session notes in Phase 4.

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

## Logging in & security (Phase 1)

First sign-in enrolls your authenticator: enter `owner` / `practice-dev-1`,
scan the QR with any TOTP app (Google Authenticator, 1Password, Authy…), and
enter the 6-digit code. Every later sign-in asks for a code — a password
alone unlocks nothing (`VerifiedApiMiddleware` gates every `/api/` route
until the session is MFA-verified).

API surface:

| Endpoint | What |
|---|---|
| `POST /api/auth/login/` | password step → `mfa_required` or enrollment materials |
| `POST /api/auth/mfa/verify/` | TOTP step → unlocks the session |
| `POST /api/auth/logout/` | ends the session |
| `GET /api/auth/me/` | who you are + MFA status |
| `GET /api/auth/csrf/` | sets the CSRF cookie for SPA POSTs |
| `GET /api/staff/` | owner/admin-only staff listing (RBAC demo) |

Clients API (Phase 2) — role-scoped responses (front desk/billing receive
fewer fields by construction):

| Endpoint | What |
|---|---|
| `GET/POST /api/clients/?q=&archived=` | list/search (name, phone, email) + create |
| `GET/PATCH /api/clients/{id}/` | detail (profile view audited) + update |
| `POST /api/clients/{id}/archive/` + `/unarchive/` | soft-archive (records are never hard-deleted) |
| `POST /api/clients/{id}/documents/` | upload (≤20 MB, UUID names on disk) |
| `GET /api/clients/{id}/documents/{doc}/download/` | authenticated, audited download — no static route exists |

Security posture so far (plan §3): Argon2id password hashing, TOTP MFA
required, ~20 min idle / ~12 h absolute session limits, per-device OTP
throttling, and an append-only audit log enforced by **Postgres triggers**
— UPDATE/DELETE/TRUNCATE on `audit_auditlog` are impossible for any role.
The role matrix lives in `accounts/policy.py` with deny-by-default DRF
permissions.

Peek at the trail (also read-only in Django admin under Audit):

```powershell
docker compose exec db psql -U practice -d practice -c "SELECT * FROM audit_auditlog ORDER BY id DESC LIMIT 10;"
```

Google Calendar (Phase 3.5) — one-way push + busy overlay:

| Endpoint | What |
|---|---|
| `GET /api/google/status/` | configured/connected state, account email, initials mode |
| `POST /api/google/connect/` | returns the Google consent URL (SPA redirects) |
| `GET /api/google/callback/` | OAuth redirect target (state-protected) |
| `POST /api/google/disconnect/` | revokes tokens + removes the connection |
| `POST /api/google/settings/` | toggle initials-only event titles |
| `GET /api/google/busy/?start=&end=` | freebusy intervals (times only, no titles) |

### Google Calendar setup (one-time, ~5 minutes)

1. Go to [console.cloud.google.com](https://console.cloud.google.com) → create/select a project
2. **APIs & Services → Library** → search "Google Calendar API" → **Enable**
3. **APIs & Services → OAuth consent screen** → External → fill app name and support
   email → add yourself as a **test user** (saves you the verification review)
4. **APIs & Services → Credentials** → **Create credentials → OAuth client ID** →
   Web application → Authorized redirect URI: `http://localhost:8080/api/google/callback/`
5. Copy the Client ID and Secret into your `.env`:
   ```
   GOOGLE_CLIENT_ID=xxxxxxxx.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=xxxxxxxx
   ```
6. `docker compose up -d --build` (recreates web + worker with the new env)
7. In the app: **Settings → Connect Google Calendar** → consent → done. Your
   sessions mirror automatically; personal Google busy times show as soft
   blocks while booking.

Scheduling API (Phase 3) — the calendar drives these; conflicts return
friendly 409s backed by DB-level exclusion constraints:

| Endpoint | What |
|---|---|
| `GET/POST /api/appointments/?start=&end=` | calendar range fetch; book single or recurring (`recurrence: {byweekday, count}`) |
| `GET/PATCH /api/appointments/{id}/` | detail + reschedule (drag in the UI) |
| `POST /api/appointments/{id}/confirm/ complete/ no-show/ cancel/` | explicit, audited status transitions |
| `POST /api/appointments/{id}/room/` | assign/free a room (roomPending flow, conflict-checked) |
| `POST /api/appointments/{id}/series/fork/` | "this and following" — statuses preserved |
| `GET /api/appointments/room-needed/` | the reminder: upcoming offline sessions with no room |
| `GET/POST /api/resources/` + `/rules/` | rooms + availability windows/blackouts |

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
