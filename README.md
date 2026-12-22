# Practice Manager

Practice management for a solo mental-health practice: scheduling, encrypted
session notes, invoicing, payment tracking, and resource management.

The full build plan lives in [`docs/plan.md`](docs/plan.md).

## Setup (new machine, 3 commands)

### 1. Clone and configure

```bash
# Mac/Linux:
git clone https://github.com/archishj/practice-manager.git
cd practice-manager
cp .env.example .env

# Windows (PowerShell):
# git clone https://github.com/archishj/practice-manager.git
# cd practice-manager
# Copy-Item .env.example .env
```

Edit `.env`:

```env
SECRET_KEY=<any random 64-character string>
POSTGRES_DB=practice_live        # your real data (or "practice" for dev/testing)
OWNER_USERNAME=<your-username>
OWNER_PASSWORD=<your-password>   # leave blank to auto-generate
GOOGLE_CLIENT_ID=                # optional, see Google Calendar below
GOOGLE_CLIENT_SECRET=
```

> **⚠ IMPORTANT — SECRET_KEY must be replaced before starting.**
> The `.env.example` ships with `SECRET_KEY=change-me-in-real-use`.
> If you leave this placeholder, the app will **refuse to start** (by design —
> it's a safety guard). Generate a real key first:
>
> ```bash
> # Windows (PowerShell):
> python -c "import secrets; print(secrets.token_urlsafe(64))"
>
> # Linux/Mac:
> python3 -c "import secrets; print(secrets.token_urlsafe(64))"
> ```
>
> Paste the output into your `.env` as the `SECRET_KEY` value, then save.

### 2. Start

```bash
docker compose up -d --build --wait
docker compose restart nginx
```

First build takes 2–5 minutes. The web container automatically creates the
database, runs migrations, and starts the server.

### 3. Create your account

```bash
docker compose exec web python manage.py setup_live
```

Open **http://localhost:8080**, log in, scan the QR code with your
authenticator app, and you're running.

---

## Day-to-day

```bash
docker compose up -d --wait       # start
docker compose down               # stop
docker compose ps                 # check status
```

## Switching between dev and live databases

Edit `.env` → change `POSTGRES_DB` → restart:

```bash
# practice      = dev (fake data, safe to experiment)
# practice_live = your real practice data

docker compose up -d --build --wait
docker compose restart nginx
```

## Google Calendar (optional)

Connects your practice calendar to your personal Google Calendar — sessions
mirror automatically, personal busy times show as soft red blocks.

### One-time Google Cloud setup (~10 minutes)

1. Go to **https://console.cloud.google.com** → create a project
2. **APIs & Services → Library** → search "Google Calendar API" → **Enable**
3. **APIs & Services → OAuth consent screen** → External → fill in app name
   and your Gmail → **Audience** → **+ Add users** → add your Gmail
   *(required — without this you'll get `Error 403: access_denied`)*
4. **APIs & Services → Credentials** → **+ Create Credentials → OAuth client ID**
   → Web application → Authorized redirect URI:
   ```
   http://localhost:8080/api/google/callback/
   ```
   *(must be exact — trailing slash, port 8080, http not https)*
5. **Push to production** (Publishing status) so your tokens don't expire
   every 7 days
6. Copy the Client ID and Secret into your `.env`:
   ```env
   GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=GOCSPX-xxxx
   ```
7. Restart: `docker compose up -d --build --wait && docker compose restart nginx`
8. In the app: **Settings → Connect Google Calendar → Allow**

### Troubleshooting

| Error | Fix |
|---|---|
| `Error 403: access_denied` | Add your Gmail as a test user (step 3 above) |
| "Google connection failed" | Check redirect URI is exactly `http://localhost:8080/api/google/callback/` |
| Sessions don't appear in Google | Worker container down — check `docker compose ps` |
| 502 error after Docker restart | `docker compose restart nginx` |
| Busy blocks disappear | Fixed — `git pull` and rebuild if you're on an old version |
| `setup_live` says "already exists" | That's fine — it's idempotent, existing data untouched |
| Build fails | Docker Desktop running? Try `docker compose build --no-cache` |
| Can't connect to database | Wait 30 seconds; check `docker compose logs db` |
| MFA enrollment fails | Check your authenticator app's clock is correct |
| Reset everything | `docker compose down -v` (**deletes all data**), then redo setup |

## Privacy rules

- **Dev database (`practice`):** fake data only — never put real client records here
- **Live database (`practice_live`):** your real data
- `.env`, `.secrets/`, `media_private/` are gitignored — never commit them
- Before entering real client records, complete the security checklist in
  [`docs/plan.md`](docs/plan.md) §3 (MFA, audit verification, backup drill)

## For developers

```bash
# Create a Python virtual environment
python3 -m venv .venv

# Mac/Linux:
source .venv/bin/activate
pip install -r requirements/dev.txt
pytest
python manage.py runserver          # http://localhost:8000
python manage.py seed_demo

# Windows (PowerShell):
# .venv\Scripts\python.exe -m pip install -r requirements\dev.txt
# .venv\Scripts\python.exe -m pytest
# .venv\Scripts\python.exe manage.py runserver
# .venv\Scripts\python.exe manage.py seed_demo

# Frontend (both platforms):
cd apps/web && npm install && npm run dev   # http://localhost:5173
```

Project structure and API documentation are in [`docs/plan.md`](docs/plan.md).
