# Practice Manager

Practice management for a solo mental-health practice: scheduling, encrypted
session notes, invoicing, payment tracking, and resource management.

The full build plan lives in [`docs/plan.md`](docs/plan.md) (phases 0–7,
domain model, HIPAA posture, verification gates).

**Status: Phase 6 (payments, bank-statement matching & ledger) complete.** Launch hardening in Phase 7.

## Dev vs Live databases

The app supports **two databases** so you can test freely and switch to real
data when ready:

| Database | Purpose | Data |
|---|---|---|
| `practice` | Dev / testing | Fake clients, fake sessions — experiment freely |
| `practice_live` | Real practice | Your actual clients and sessions |

**Which database is active** is controlled by one line in your `.env`:

```env
POSTGRES_DB=practice        # ← change to practice_live when ready for real data
```

After changing it, restart the stack:

```powershell
docker compose up -d --build --wait
docker compose restart nginx
```

**To set up the live database** (first time only):

```powershell
# Temporarily point at the live database
$env:POSTGRES_DB = "practice_live"; $env:POSTGRES_HOST = "localhost"
$env:POSTGRES_USER = "practice"; $env:POSTGRES_PASSWORD = "practice_dev_password"
$env:DJANGO_SETTINGS_MODULE = "config.settings.dev"; $env:SECRET_KEY = "temp"

# Apply migrations and create your owner account
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py shell -c "from django.contrib.auth import get_user_model; from core.models import Organization; org, _ = Organization.objects.get_or_create(name='My Practice', defaults={'default_timezone': 'Asia/Kolkata', 'currency': 'INR'}); User = get_user_model(); u, _ = User.objects.get_or_create(username='owner', defaults={'email': 'you@yourpractice.com', 'first_name': 'Your'}); u.is_staff = True; u.is_superuser = True; u.set_password('CHANGE-ME'); u.save(); u.staff_profile.org = org; u.staff_profile.role = 'OWNER'; u.staff_profile.timezone = 'Asia/Kolkata'; u.staff_profile.save()"

# Clean up the temp env vars
Remove-Item Env:POSTGRES_DB, Env:POSTGRES_HOST, Env:POSTGRES_USER, Env:POSTGRES_PASSWORD, Env:DJANGO_SETTINGS_MODULE, Env:SECRET_KEY
```

Then set `POSTGRES_DB=practice_live` in `.env` and restart the stack. On first
login you'll go through MFA enrollment (scan the QR with your authenticator).

## Privacy ground rules (read before entering any real client data)

- **Dev database (`practice`):** synthetic data only — `seed_demo` creates fake
  clients; nothing in dev should ever touch real client records.
- **Live database (`practice_live`):** your real data. Before entering real
  client records, the plan §3 "before real data" checklist must be completed
  and signed off (MFA, audit verification, backup/restore drill).
- `.secrets/`, `media_private/`, and `.env` are gitignored on purpose — never
  commit them.

## Prerequisites

- Python 3.12+ (local dev; Docker image pins 3.12)
- Node.js 20+ (22 recommended)
- Docker Desktop (for Postgres and the production-like stack)
- Git

## Fresh setup on a new machine

Everything you need to go from a clean computer to a running practice manager.
Follow these steps top to bottom.

### Step 1: Install the prerequisites

| Tool | Download link | What it does |
|---|---|---|
| **Git** | https://git-scm.com/downloads | Clones the code from GitHub |
| **Docker Desktop** | https://www.docker.com/products/docker-desktop | Runs the app + database in containers |
| **Python 3.12+** | https://www.python.org/downloads | Runs Django locally (for tests, migrations, seeding) |
| **Node.js 20+** | https://nodejs.org | Builds the frontend (only needed for development) |

After installing Docker Desktop, **open it once** and wait until it shows
"Engine running" (whale icon in system tray, green dot).

### Step 2: Clone the repository

```powershell
git clone https://github.com/archishj/practice-manager.git
cd practice-manager
```

### Step 3: Create your `.env` file

The `.env` file holds your secrets. It is **never committed to git** (that's
deliberate — check `.gitignore`). Create it from the template:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set these values:

```env
# REQUIRED: generate a real key
SECRET_KEY=<run the command below and paste the output>

# Which database to use:
#   practice      = dev/testing (fake data, safe to experiment)
#   practice_live = your real practice data
POSTGRES_DB=practice_live

# Database credentials (these create the Postgres user on first startup)
POSTGRES_USER=practice
POSTGRES_PASSWORD=<pick a strong password>

# Google Calendar (optional — see the Google Calendar setup section below)
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
```

Generate a SECRET_KEY:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Save and close the file.

### Step 4: Start the Docker stack

This builds the app, starts Postgres, runs migrations, and boots all four
containers (database, web server, background worker, reverse proxy):

```powershell
docker compose up -d --build --wait
```

First build takes 2-5 minutes (downloading base images, installing Python and
Node dependencies, building the frontend). Subsequent builds use cached
layers and are much faster.

When it finishes, verify all four containers are healthy:

```powershell
docker compose ps
```

You should see:
```
NAME                        STATUS
practice-manager-db-1       Up (healthy)
practice-manager-web-1      Up (healthy)
practice-manager-worker-1   Up (healthy)
practice-manager-nginx-1    Up
```

> **If you see a 502 error** when opening the app: this happens after the
> web container is rebuilt and gets a new IP address. Fix it with:
> ```powershell
> docker compose restart nginx
> ```

### Step 5: Create the live database (first time only)

The Docker stack creates the `practice` (dev) database automatically.
You need to create the `practice_live` database manually, once:

```powershell
docker compose exec -T db createdb -U practice practice_live
```

Now point the app at it (edit `.env` → `POSTGRES_DB=practice_live`) and restart:

```powershell
docker compose up -d --build --wait
docker compose restart nginx
```

The web container's startup command runs `manage.py migrate` automatically,
so the live database gets all tables created.

### Step 6: Create your owner account (first time only)

Open a Python shell against the live database to create your account:

```powershell
$env:POSTGRES_DB = "practice_live"; $env:POSTGRES_HOST = "localhost"
$env:POSTGRES_USER = "practice"; $env:POSTGRES_PASSWORD = "your-password-from-.env"
$env:DJANGO_SETTINGS_MODULE = "config.settings.dev"; $env:SECRET_KEY = "temp"

python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements\dev.txt
.venv\Scripts\python.exe manage.py shell -c "from django.contrib.auth import get_user_model; from core.models import Organization; org, _ = Organization.objects.get_or_create(name='My Practice', defaults={'default_timezone': 'Asia/Kolkata', 'currency': 'INR'}); User = get_user_model(); u, _ = User.objects.get_or_create(username='owner', defaults={'email': 'you@yourpractice.com', 'first_name': 'Your'}); u.is_staff = True; u.is_superuser = True; u.set_password('PICK-A-STRONG-PASSWORD'); u.save(); u.staff_profile.org = org; u.staff_profile.role = 'OWNER'; u.staff_profile.timezone = 'Asia/Kolkata'; u.staff_profile.save()"

# Clean up the temp env vars
Remove-Item Env:POSTGRES_DB, Env:POSTGRES_HOST, Env:POSTGRES_USER, Env:POSTGRES_PASSWORD, Env:DJANGO_SETTINGS_MODULE, Env:SECRET_KEY
```

Replace `you@yourpractice.com` and `PICK-A-STRONG-PASSWORD` with your real
values.

### Step 7: First login (MFA enrollment)

1. Open **http://localhost:8080**
2. Log in with username `owner` and the password you chose in Step 6
3. Since there's no MFA device yet, you'll see a **QR code** — scan it with
   your authenticator app (Google Authenticator, Authy, 1Password, etc.)
4. Enter the 6-digit code from your app
5. You're in. **Bookmark http://localhost:8080** — this is your practice.

### Step 8: Connect Google Calendar (optional)

Follow the detailed guide in the **"Google Calendar setup"** section below.
The short version:

1. Set up a Google Cloud OAuth client (one-time, ~10 minutes)
2. Put the credentials in your `.env`
3. In the app: **Settings → Connect Google Calendar → Allow**

Once connected, every session you book mirrors to your Google Calendar
automatically, and your personal Google Calendar busy times appear as soft
red blocks on the practice calendar.

### Step 9: Add your real clients

Go to **Clients → New client** and add your actual clients. This is now your
live database — only enter real data here.

### Quick reference (after initial setup)

Once everything is set up, day-to-day usage is just:

```powershell
# Start the app
docker compose up -d --wait

# Stop everything
docker compose down

# Check it's running
docker compose ps
curl http://localhost:8080/api/health/

# If you get 502 after a restart
docker compose restart nginx
```

### Troubleshooting a fresh setup

| Problem | Fix |
|---|---|
| `docker compose up` fails with build errors | Make sure Docker Desktop is running (green whale icon). Try `docker compose build --no-cache` |
| 502 error when opening the app | `docker compose restart nginx` (nginx cached an old container IP) |
| Can't connect to the database | Wait 30 seconds after startup; run `docker compose logs db` to check Postgres is ready |
| `createdb: database "practice_live" already exists` | That's fine — it was already created. Skip Step 5. |
| Login page shows but MFA enrollment fails | Make sure your authenticator app's clock is correct (TOTP is time-sensitive) |
| Forgot to set `POSTGRES_DB=practice_live` | Edit `.env`, then `docker compose up -d --build --wait && docker compose restart nginx` |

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

### Google Calendar setup (one-time, ~10 minutes)

This connects your practice calendar to your personal Google Calendar so
sessions mirror automatically. Follow every step carefully — a single
wrong character in the redirect URI will cause a silent failure.

#### Step 1: Create a Google Cloud project (2 min)

1. Go to **https://console.cloud.google.com**
2. If you don't have a project yet, click the project dropdown (top bar) →
   **New Project** → name it anything (e.g., "Practice Manager") → **Create**
3. Select your new project from the dropdown

#### Step 2: Enable the Google Calendar API (1 min)

1. Left menu → **APIs & Services** → **Library**
2. Search for **"Google Calendar API"**
3. Click on it → click the blue **Enable** button
4. Wait for it to finish (takes a few seconds)

#### Step 3: Configure the OAuth consent screen (3 min)

1. Left menu → **APIs & Services** → **OAuth consent screen**
2. Choose **External** → click **Create**
3. Fill in:
   - **App name:** Practice Manager (or anything you like)
   - **User support email:** your Gmail address
   - **Developer contact:** your Gmail address
4. Click **Save and Continue** through the Scopes and Summary pages
   (you don't need to add scopes manually — the app requests them at runtime)
5. **IMPORTANT:** Click on **Audience** (or "Test users" in the sidebar) →
   **+ Add users** → enter your Gmail address → **Add**
   > Without this step, you'll get `Error 403: access_denied` when trying
   > to connect — Google blocks anyone not on the test-user list

#### Step 4: Create OAuth credentials (2 min)

1. Left menu → **APIs & Services** → **Credentials**
2. Click **+ Create Credentials** → **OAuth client ID**
3. Application type: **Web application**
4. Name: anything (e.g., "Practice Manager Local")
5. Under **Authorized redirect URIs**, click **+ Add URI** and enter:
   ```
   http://localhost:8080/api/google/callback/
   ```
   **⚠ Must be exact** — including the trailing slash, using port **8080**
   (not 8000), and `http://` (not `https://`)

   Common mistakes that cause failures:
   | ❌ Wrong | ✅ Correct |
   |---|---|
   | `http://localhost:8080/api/google/callback` | `http://localhost:8080/api/google/callback/` |
   | `http://localhost:8000/api/google/callback/` | `http://localhost:8080/api/google/callback/` |
   | `https://localhost:8080/api/google/callback/` | `http://localhost:8080/api/google/callback/` |

6. Click **Create**
7. Copy the **Client ID** and **Client Secret** shown on the popup
   (the Secret looks like `GOCSPX-...`)

#### Step 5: Add credentials to your .env file (1 min)

Open `C:\Users\archi\Projects\practice-manager\.env` in any text editor and
add these two lines (or replace the placeholders if they're already there):

```env
GOOGLE_CLIENT_ID=paste-your-client-id-here.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=paste-your-secret-here
```

Save the file.

#### Step 6: Restart the Docker stack (1 min)

The containers need to pick up the new environment variables:

```powershell
docker compose up -d --build --wait
docker compose restart nginx
```

#### Step 7: Connect from the app

1. Open **http://localhost:8080** and log in
2. Navigate to **Settings** in the sidebar
3. Click the **Connect Google Calendar** button
4. Google will show a consent screen asking for permission to:
   - *"See, edit, share, and permanently delete all calendar events"*
   - *"View events on all your calendars"*
   - *"See your primary Google Account email address"*
5. Click **Allow**
6. You'll be redirected back to the Settings page with a green
   *"Google Calendar connected"* banner

#### Step 8: Verify it works

1. Go to the **Calendar** page and book a test session
2. Open **https://calendar.google.com** in a new tab — the session should
   appear within a few seconds (processed by the async worker)
3. You should also see an **"Open in Google Calendar ↗"** link on the
   calendar page toolbar

#### Troubleshooting

| Error | Cause | Fix |
|---|---|---|
| `Error 403: access_denied` | Your email isn't registered as a test user | Step 3, item 5: add your Gmail to the test users list |
| "Google connection failed" on redirect back | Redirect URI mismatch — the URI in Google Cloud Console doesn't exactly match `http://localhost:8080/api/google/callback/` | Step 4, item 5: check character for character (trailing slash, port 8080, http not https) |
| "Google connection failed" and logs show `401 on userinfo` | Missing the `userinfo.email` scope | This is already fixed in the code (v4) — just make sure you're on the latest build |
| Nothing happens when clicking Connect | `.env` credentials not picked up | Make sure you did Step 6 (restart the stack) |
| Sessions don't appear in Google Calendar | Worker container not running | `docker compose ps` — worker should show "Up (healthy)" |
| 502 error after Docker restart | nginx cached the old container IP | `docker compose restart nginx` |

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
