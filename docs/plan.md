# Implementation Plan: Mental Health Practice Management Application
**Version 3 (final) — approved for build · 2026-11-24**

---

## 0. Scope & Locked Decisions

| Decision | Choice |
|---|---|
| Deployment model | Single-practice internal tool; `orgId` on every model/query so multi-tenant SaaS is possible later without rework |
| Regulatory posture | US / HIPAA (BAA-covered hosting when deployed; HIPAA-grade audit/encryption from day 1) |
| Users at v1 | Solo practitioner only; RBAC policy engine still built so limited roles (bookkeeper/VA) are additive later |
| Billing model | Self-pay only (invoices, packages, manual payments); no insurance claims; superbills possible post-v1 |
| Session type | Individual 1:1 therapy (appointment : client : practitioner) |
| Backend | Python — Django 5.x + Django REST Framework |
| Frontend | React 18 + Vite + TypeScript SPA (TanStack Query, FullCalendar), served by Django as static files |
| Database | PostgreSQL 16 (`USE_TZ=True`, all timestamps `timestamptz`) |
| Initial hosting | Local-first: Docker Compose (Postgres + gunicorn + nginx). AWS (EC2/ECS + RDS + S3 + KMS, BAA) later via config flip — no app rewrite |
| Reminders | Not in v1 (additive later: django-q2 scheduler is already wired) |
| Client documents | In v1, stored on local server filesystem (UUID filenames, auth-gated, audited); S3 with SSE-KMS at AWS time |
| Money | Integer cents fields everywhere — no floats |
| Currency | USD, single currency; invoice schema supports an optional tax line if ever needed |

**Deferred (post-v1, all additive):** care-team note sharing, group therapy, reminders (email/SMS), Stripe online payments, superbills/insurance claims, 2-way calendar sync, multi-tenant onboarding, client-facing portal.

---

## 1. System Architecture

Modular monolith — one deployable, one ACID database. The five modules are code-separated but share one DB for the transactional integrity clinical/billing flows require (e.g., payment + allocation + ledger entry in one transaction).

```
┌───────────────────────────────────────────────────────────┐
│  React + Vite SPA (served as Django static files)         │
│  Calendar UI · note editor · billing views · dashboard    │
└───────────────┬───────────────────────────────────────────┘
                │  DRF JSON API (session cookie auth)
┌───────────────▼───────────────────────────────────────────┐
│  Django 5.x project                                       │
│  apps: accounts · audit · clients · resources ·           │
│        scheduling · notes · billing · core                │
│  DRF: role-scoped serializers, throttling, permissions    │
│  django-q2 workers: recurrence materialization, PDFs,     │
│                     (future: reminders, webhooks)          │
└───────────────┬───────────────────────────────────────────┘
                │
      ┌─────────▼───────────┐
      │ PostgreSQL 16       │   Pluggable seams (interfaces in core/):
      │ orgId on all tables │   - KeyProvider: LocalFileKeyProvider → AwsKmsKeyProvider
      │ exclusion constraints│  - FileStorage: FileSystemStorage → django-storages S3
      └─────────────────────┘
```

### Stack components

| Layer | Choice | Rationale / trade-off |
|---|---|---|
| Backend | Django 5.x + DRF | Mature auth/migrations; `django.contrib.postgres` gives first-class `ExclusionConstraint` for double-booking; Python-native `zoneinfo` + `dateutil.rrule` for recurrence/DST |
| Auth | Django sessions + Argon2 hasher + `django-otp` (TOTP MFA) | No third-party identity vendor → no separate BAA, one perimeter. DRF rides Django session cookies |
| RBAC | Custom `can(user, action, obj)` policy module + DRF permission classes + role-scoped serializers | Single enforcement point; low-privilege roles never receive note content in any payload by construction |
| Background jobs | `django-q2` with ORM broker (no Redis) | Tiny volume at solo scale; swap to Celery later if ever needed |
| PDF | WeasyPrint | Pure-Python invoice/statement PDFs; Docker image needs pango/cairo libs |
| Audit | Custom append-only `AuditLog` + service layer | Existing libs track model changes, not *reads* — HIPAA needs `NOTE_VIEWED` |
| Django admin | Kept, locked to owner account only, logins audited | Accelerator for data fixes; PHI models minimally registered; consider IP allowlist |

### Module decoupling rules (unchanged through build)

1. **Appointment is the central fact**; Notes and InvoiceLineItems reference it.
2. **Canceling an appointment never cascades** to notes or invoices — it sets status and emits an event; billing surfaces a warning and the owner decides (keep / void / credit).
3. **Money state is derived**: invoice balance = `total − Σ allocations + Σ refunded allocations`. No stored `paid` boolean.
4. **Modules communicate via an in-process event bus** (`appointment.completed`, `appointment.canceled`, `invoice.paid`) — scheduling must not import billing code.
5. Only `core/` (org scoping, policy, audit, events, money utils) is shared.

---

## 2. Core Domain & Database Schema

### Project layout

```
practice/                  # Django project
├── config/                # settings/{base,dev,prod}.py, urls.py, q2 config
├── accounts/              # StaffProfile(role), MFA, session policy
├── audit/                 # AuditLog model + audit() service + middleware
├── clients/               # Client, consent, ClientDocument, archive
├── resources/             # Room/Equipment/Material, availability rules, blackouts
├── scheduling/            # Appointment, RecurrenceSeries, conflicts, q2 jobs
├── notes/                 # SessionNote, NoteAddendum, encryption, signing
├── billing/               # Invoice, LineItem, Package, Payment, Allocation, Refund, LedgerEntry
├── core/                  # org-scoped manager, policy engine, events, money, KeyProvider, FileStorage
├── media_private/         # client docs (UUID filenames; NEVER static-served)
apps/web/                  # React SPA (Vite)
docker-compose.yml         # postgres + web(gunicorn) + nginx
Dockerfile                 # includes pango/cairo for WeasyPrint
```

### Models (condensed)

```
Organization: id, name, defaultTimezone (IANA), currency, invoiceSeq (counter row)
User (Django) + StaffProfile: user, org, role, timezone, isActive
Role enum: OWNER, ADMIN, PRACTITIONER, FRONT_DESK, BILLING, AUDITOR   # policy-ready; v1 UI only for PRACTITIONER/OWNER

Client: org, firstName, lastName, dob, phone, email, emergencyContact,
        consentToEmail, consentToText, consentOnFileAt, archivedAt (soft-archive; PII never hard-deleted)

ClientDocument: client, kind (INTAKE|CONSENT|OTHER), originalFilename,
                storedName (UUID), contentType, size, uploadedAt        # private dir, auth-gated access, DOC_VIEWED audited

Resource: org, type (ROOM|EQUIPMENT|MATERIAL), name, capacity, requiresBooking
ResourceAvailabilityRule: resource, weekday, startTime, endTime,         # local time + org tz
                          validFrom, validUntil, blackout(bool)

RecurrenceSeries: org, rrule (RFC-5545 string), timezone (IANA),
                  horizonUntil (instances materialized to here)

Appointment: org, seriesId?, client, practitioner,
             startTz, endTz (timestamptz), durationMin,
             bufferedStart, bufferedEnd (shadow columns for constraint),
             status (SCHEDULED|CONFIRMED|COMPLETED|CANCELED|NO_SHOW),
             cancelReason?, canceledAt?, canceledBy?, logisticsNote?, version (optimistic lock)
AppointmentResource: appointment × resource, qty

SessionNote: org, appointment (1:1 unique), client, author,
             status (DRAFT|SIGNED), contentEncrypted (bytes), contentKeyRef,
             signedAt?, signedBy?, version (optimistic lock on drafts)
NoteAddendum: note, contentEncrypted, author, createdAt

PackagePurchase: org, client, name, sessionsTotal, sessionsUsed, unitPrice, invoiceId?

Invoice: org, number (unique, sequential, assigned at ISSUED), client,
         status (DRAFT|ISSUED|PARTIAL|PAID|VOID), issueDate, dueDate,
         subtotal, total (persisted snapshots), voidedAt?, voidReason?
InvoiceLineItem: invoice, appointmentId?, serviceDate (snapshot — survives reschedule),
                 description, quantity, unitPriceCents, totalCents,
                 packagePurchaseId?, kind (SESSION|PACKAGE|CUSTOM)

Payment: org, client, amountCents, method (CARD|CASH|CHECK|ACH|OTHER),
         receivedAt, gatewayRef?, recordedBy
Allocation: payment × invoice, amountCents                # partials & multi-invoice
Refund: payment, amountCents, reason, refundedAt

LedgerEntry (APPEND-ONLY): org, entryDate, client, invoiceId?,
             type (CHARGE|PAYMENT|REFUND|CREDIT|ADJUSTMENT), amountCents (signed), memo?, createdBy

AuditLog (APPEND-ONLY): org, actor, action, entityType, entityId, ip, userAgent, createdAt
             # metadata only — never note content or full PII payloads
```

### Double-booking prevention (DB is source of truth)

```python
class Meta:
    constraints = [
        ExclusionConstraint(
            name="no_overlap_practitioner",
            expressions=[
                ("practitioner", RangeOperators.EQUAL),
                (Func("buffered_start", "buffered_end", function="tstzrange"),
                 RangeOperators.OVERLAPS)],
            condition=Q(status__in=["SCHEDULED", "CONFIRMED"]),
        )]
# Same constraint per bookable Resource (rooms, capacity-1 equipment).
# buffered_start/end = (start − bufferBefore, end + bufferAfter) — buffers enforced in DB.
# Optional per-org constraint on client_id (parallel providers) — off by default.
# UI does a friendly pre-check; the constraint is the hard guarantee against races.
```

### Timezone policy

- All timestamps `timestamptz` (UTC storage); display tz from user/org preference.
- Recurrence stores **local wall time + IANA zone**; each materialized instance's UTC start computed per occurrence (a Tues 15:00 series stays 15:00 local across DST).
- django-q2 daily job extends the materialization horizon (~6–12 months).
- Series edits offer **"this occurrence" vs "this and following"** (fork new series).

### State machines

```
Appointment: SCHEDULED → CONFIRMED → COMPLETED
             SCHEDULED/CONFIRMED → CANCELED (reason, audited)
             SCHEDULED/CONFIRMED → NO_SHOW
             terminal states never deleted; ADMIN-only reopen, audited

SessionNote: DRAFT → SIGNED (immutable; corrections via NoteAddendum only)
             DRAFT edits require optimistic version match

Invoice:     DRAFT → ISSUED → (PARTIAL ↔) PAID      [PARTIAL/PAID derived from allocations]
             DRAFT → VOID (clean)
             ISSUED → VOID only if balance fully refunded/credited (audited)

Payment:     never edited — corrections are reversing entries (Refund + negative LedgerEntry)
LedgerEntry:  append-only; no UPDATE/DELETE grants for app DB user
```

### Edge cases → resolution (memorize these; they drive the tests)

| Edge case | Resolution |
|---|---|
| Cancel an appointment that has an invoice/payment | Cancel touches appointment only. Billing listens to `appointment.canceled` → warns (open invoice $X, unallocated payment $Y). Owner picks keep / void / credit. Nothing cascades silently. |
| Reschedule a booked session with a signed note | Same row updated (id preserved → note link intact); constraint re-validated; before/after audited. Invoice line items keep `serviceDate` snapshot so issued invoices never mutate. |
| Partial payment then refund | Allocation rows per invoice; refunds reverse specific allocations; balance always recomputed. |
| Package 8/10 used, client cancels #9 | Redemptions exist only for COMPLETED sessions; canceling doesn't consume credit. Unused-balance refund = CREDIT ledger entry. |
| Concurrent double-booking attempt | Exclusion constraint rejects one tx → API 409 with conflicting holder. |
| Two edits to one draft note | Optimistic `version` → second save gets 409 + reload prompt. |
| DST fall-back (1:30am appointment) | Local-time recurrence rule + per-occurrence UTC computation; ambiguous instances flagged in UI. |
| Invoice numbering gaps | Number assigned at ISSUED via `select_for_update` on org counter row in same tx — gap-free, no duplicates. |
| Payment recorded but ledger write fails | Payment + Allocation + LedgerEntry in ONE transaction — impossible to diverge. |

---

## 3. Security, Privacy & Data Protection

### RBAC matrix (policy engine enforces; v1 ships polished UI for practitioner/owner only)

| Capability | Owner/Admin | Practitioner | Front Desk | Billing | Auditor |
|---|---|---|---|---|---|
| View schedule | ✅ | ✅ | ✅ | ❌ | ✅ (read) |
| View client contact | ✅ | ✅ | ✅ | limited | ✅ |
| **View note content** | 🔒 break-glass | ✅ author only (v1) | ❌ | ❌ | ❌ (meta only) |
| Create/edit/sign own drafts | ✅ | ✅ | ❌ | ❌ | ❌ |
| Create/edit appointments | ✅ | ✅ | ✅ | ❌ | ❌ |
| Invoices/payments | ✅ | ❌ | ❌ | ✅ | ❌ |
| Manage users/roles | ✅ | ❌ | ❌ | ❌ | ❌ |
| View audit log | ✅ | ❌ | ❌ | ❌ | ✅ |

Implementation: one `can(user, action, obj)` policy module called by every DRF permission class AND every service method; role-scoped serializers guarantee note content is absent from every non-author payload (not merely hidden in UI).

### Audit logging
- Append-only table; no UPDATE/DELETE grant for the app DB role.
- Audited events: `NOTE_VIEWED`, `NOTE_BREAK_GLASS_VIEWED`, `NOTE_EDITED`, `NOTE_SIGNED`, `DOC_VIEWED`, client PII profile views, invoice/payment changes, role changes, logins + failed logins.
- **Metadata only** — never note bodies or full PII (logs get backed up/replicated more loosely than PHI; must be safe by construction).
- Audit writes in the same transaction as the action.

### Encryption
| Layer | Approach |
|---|---|
| In transit | TLS 1.2+ everywhere, HSTS |
| At rest (local v1) | OS disk encryption (BitLocker) + private dirs with UUID filenames for documents |
| Note content (DB) | App-level envelope encryption from day 1: `LocalFileKeyProvider` (key file in secrets dir) → `AwsKmsKeyProvider` (KMS-wrapped per-org data key, `contentKeyRef`) at deploy time. A raw DB dump alone never exposes clinical narratives. |
| At rest (AWS later) | RDS storage encryption + S3 SSE-KMS |
| Secrets | Env/secret files never committed; cloud secret manager at AWS time |
| Backups | Encrypted, PITR when on RDS; restore **practiced** before real data |

### Auth hardening
- Argon2 hasher; TOTP MFA via `django-otp`, enforced after Phase 1.
- HttpOnly/SameSite session cookies; idle timeout ~15–20 min; absolute timeout ~12 h; throttling + lockout on auth endpoints.
- Org scoping from the session (never from request input); consider Postgres RLS as a backstop.

### Must be completed BEFORE entering real client records
1. BAA signed with hosting/DB provider (AWS or managed HIPAA PaaS) — plus SES/Postmark & Twilio if/when reminders ship.
2. MFA enforced on the owner account; argon2 active; session timeouts set.
3. Audit log verified append-only; note-read auditing demonstrated.
4. Note encryption live; key-rotation procedure documented/tested.
5. Backup + documented restore drill completed at least once.
6. Prod checklist: `DEBUG=False`, ALLOWED_HOSTS, HSTS/TLS, secure cookies, throttling on auth, `pip-audit` in CI.
7. Django admin locked to owner account (consider IP allowlist).
8. Written retention policy: archive-only for client records (medical-record retention forbids deletion); document staff-access procedure.
9. Dev/staging only ever runs synthetic seed data (`seed_demo` management command) — PHI never leaves production.

---

## 4. Phased Build Roadmap (vertical slices)

Each phase ends demoable with a verification gate. Stop after any phase → coherent app.

### Phase 0 — Foundation (wk 1)
**Build:** monorepo (`practice/` Django project + `apps/web` React), split settings (base/dev/prod), Docker Compose (postgres + web/gunicorn + nginx), Dockerfile incl. WeasyPrint system libs, CI (lint, `pip-audit`, pytest), DRF skeleton + throttling, structured JSON logging (no PHI), `core/` seams (KeyProvider, FileStorage, org manager, events), `seed_demo` management command (fake org/users/clients), React+Vite+TS scaffold served at `/`, design tokens/layout shell.
**Verify:** `docker compose up` → health endpoint + migrated DB; seed runs; SPA loads; CI green.

### Phase 1 — Auth, tenancy, RBAC, audit (wk 2)
**Build:** `accounts/` (StaffProfile, roles, MFA via django-otp), session idle-timeout middleware, `audit/` (model + service + login/failed-login middleware), `can()` policy engine + DRF permission classes, role-scoped serializer pattern, single-user UX polish (own account only).
**Verify:** MFA required on login; forbidden endpoint → 403; SQL UPDATE/DELETE on `audit_log` denied to app DB user; every route org-scoped.

### Phase 2 — Clients & documents (wk 2–3)
**Build:** `clients/` CRUD + search (debounced server-side), consent flags (`consentToEmail/Text`, `consentOnFileAt`), emergency contact, soft-archive, `ClientDocument` upload/view via auth-gated streaming view (UUID names in `media_private/`, `DOC_VIEWED` audited), PII-view audit on profile.
**Verify:** upload + view a doc (log shows the access); file not reachable via static URL guess; archived client hidden from default lists, reachable via flagged search; audit shows profile views.

### Phase 3 — Scheduling & resources (wk 3–5) — largest phase
**Build:** `resources/` (types, capacity, availability rules + blackouts); `scheduling/` (appointment CRUD, reschedule, cancel w/ reason, CONFIRMED/NO_SHOW), buffered shadow columns + `ExclusionConstraint` (practitioner + each bookable resource), `RecurrenceSeries` (`dateutil.rrule` + `zoneinfo`), django-q2 materialization job (daily horizon extension), occurrence-vs-series edit semantics; React FullCalendar week/day grids with conflict errors rendered inline.
**Verify:** two browsers submit same slot concurrently → exactly one 409; weekly 15:00 series across Nov DST stays 15:00 local; 10-min buffer blocks back-to-back; blackout windows reject; cancel one occurrence leaves the series intact; "this and following" forks the series.

### Phase 4 — Session notes (wk 5–6)
**Build:** `notes/` — note per appointment (1:1), template support (SOAP/free-form), draft autosave, optimistic `version`; **sign → immutable** (app guard + DB trigger belt-and-braces); corrections via addenda; envelope encryption (pluggable KeyProvider); `NOTE_VIEWED / NOTE_BREAK_GLASS_VIEWED / NOTE_EDITED / NOTE_SIGNED` audit entries; role-scoped serializers guarantee content absent from non-author payloads.
**Verify:** raw API response for a low-priv role contains no note field; signed-note edit rejected; two-tab draft edit → second save 409 + reload; addendum renders beneath signed note; DB dump text editor shows ciphertext.

### Phase 5 — Invoicing (wk 6–7)
**Build:** `billing/` — invoice from unbilled-completed-sessions picker, line items with `serviceDate` snapshots, custom items, package purchases; draft (editable) → ISSUED (gap-free numbering via `select_for_update` counter) → VOID (reason, audited); `PARTIAL/PAID` derived logic stubbed + unit-tested now; WeasyPrint PDF via q2 job; `appointment.canceled` → warning banner on open invoices.
**Verify:** 3-line invoice sums exact in cents; void draft then issue → no numbering gap/reuse; reschedule-then-invoice shows original service date; PDF renders; cancel-with-open-invoice prompts keep/void/credit.

### Phase 6 — Payments & ledger (wk 7–8)
**Build:** record payment → allocate to one or more invoices (partials natural); derived balances; refunds reverse allocations and restore balance; append-only `LedgerEntry` written in the same transaction as every money action; corrections = reversing entries; reconciliation report (period ledger sums vs payments − refunds) + client statement with running balance.
**Verify:** $200 → pay $50 → PARTIAL/$150; refund $50 → $200; one payment across two invoices splits correctly; reconciliation ties to the cent; SIGKILL mid-payment never leaves payment-without-ledger (same tx).

### Phase 7 — Polish, hardening, launch prep (wk 8–9)
**Build:** dashboard (today's schedule, unsigned notes, outstanding balances, room utilization), settings (org tz/currency, buffer defaults, cancellation-fee policy), performance pass (calendar indexes, pagination), the §3 "before real data" checklist walked and signed, backup/restore drill, admin runbook + staff onboarding doc. Optional: AWS deployment (config flip) if ready.
**Verify:** 6 months × 5-clinician-equivalent seeded data → calendar < 1 s; restore drill recovers to a chosen point; full checklist signed off; IDOR spot-check (guessed UUIDs from another org unreachable).

---

## 5. Future enhancements (all additive — no schema surgery)

1. **Limited staff logins** (bookkeeper/VA): roles already in the policy engine; add tailored screens.
2. **Reminders**: q2 scheduled jobs + SES/Twilio (BAAs) honoring consent flags.
3. **Stripe online payments**: webhook → Payment + Allocation (signature-verified, idempotent by event id).
4. **Group therapy**: appointment-participant join table; per-participant notes/billing.
5. **Care-team note sharing**: `CareTeamAssignment` model + policy change.
6. **Superbills**: additive invoice variant with client insurance fields.
7. **Calendar sync (Google/Outlook)**: its own mini-project; treat as post-v1.
8. **Multi-tenant SaaS**: orgId already everywhere; add onboarding + plan billing.

---

## 6. Learning Guide — The Full-Stack Picture (for the owner: Python dev, new to frontend)

*Added at the owner's request. Going forward, every build session includes a short "what & why" walkthrough: which files were touched, what each contributes, and one concept worth understanding deeply. This appendix is the persistent reference.*

### 6.1 What a full-stack app is, in one page

Four cooperating layers, one source of truth:

```
[ Browser: React SPA ] <--> [ nginx ] <--> [ gunicorn: N × Django ] <--> [ Postgres ]
      renders UI               routes/TLS      your Python rules            the data
```

- **Postgres** stores everything and enforces the hard rules (uniqueness, no-overlap
  exclusion constraints, append-only via permissions). Not even buggy application
  code can violate a constraint the database owns.
- **Django + DRF** is your Python layer: authentication, permissions ("who may see
  what"), validation, and translation objects ↔ JSON. Nothing reaches the DB
  except through rules written here.
- **React (`apps/web`)** is a program running in the browser. It fetches JSON and
  renders pages; user actions go back as HTTP calls. It holds no truth of its own —
  the server is always the source of truth.
- **nginx + gunicorn** are how Python serves many users: gunicorn runs several
  copies of the Django process; nginx fronts them (TLS, ports, proxying).
- **Docker** makes your laptop and the future AWS server run byte-identical
  environments. Compose is just a small manifest describing which containers run.
- **django-q2** is "cron inside your app," backed by the same Postgres — no Redis.

### 6.2 The one loop that explains every feature

Every feature in this plan is the same round trip with more rules attached:

1. React calls `GET/POST /api/...` (session cookie rides along automatically).
2. nginx — or Vite's dev proxy in development — forwards to gunicorn.
3. Django's URL router picks a DRF view; the session identifies the caller.
4. The policy layer (`can(user, action, obj)`) decides whether this role may do
   this thing. One enforcement point, called by every route.
5. The view/serializer validates input and reads/writes Postgres via the ORM —
   inside a transaction whenever money or notes are involved — and writes audit
   entries for anything sensitive.
6. JSON returns; React re-renders.

The green "System status" card on the Today page (http://localhost:8080) is this
whole loop in miniature. Scheduling, notes, invoicing, payments: same loop,
richer rules.

### 6.3 Frontend concepts translated into Python terms

| In `apps/web` | Python-world equivalent |
|---|---|
| Component (a `.tsx` function returning JSX) | a function that returns HTML — like f-strings that automatically re-run when their inputs change |
| Props | function arguments |
| `useState` | a local variable that triggers a re-render when assigned |
| TanStack Query | `requests` + caching + auto-refetch, so you never hand-manage fetch state per component |
| TypeScript | mypy, but enforced by the build — `npm run build` fails on type errors the way ruff fails on lint |
| npm / `package-lock.json` / `npm ci` | pip / pinned requirements / `pip install -r` |
| Vite dev server (`npm run dev`) | the frontend's `runserver` — hot reload, proxies `/api` to Django :8000 |
| Vite build (`npm run build`) | "compiles" the SPA into static files that Django serves; there is no JS build step on the server |

### 6.4 Phase-by-phase: what we build, why this order, what it teaches

| Phase | Builds | Why now | Full-stack concept it teaches |
|---|---|---|---|
| 0 ✅ | Skeleton, Docker, CI, SPA shell | Everything else plugs into a running loop | The request lifecycle end-to-end; containers as reproducible environments |
| 1 | Login, MFA, roles, audit | Security before any data exists | Cookies/sessions/CSRF — how web auth actually works; one enforcement point for permissions; append-only audit as a design pattern |
| 2 | Clients CRUD + private documents | The simplest real module, end to end | The classic loop — list/detail/create/edit forms in React over a DRF API; private file handling |
| 3 | Calendar, rooms, recurrence | The domain heart; hardest data modeling | DB-level exclusion constraints; timestamptz vs wall-clock time; background jobs (recurrence materialization); interactive UI over complex state |
| 4 | Session notes | The most sensitive data | Encryption by construction (envelope keys), immutability after signing, auditing every read |
| 5 | Invoices, packages | Read-side of money | Derived vs stored state; snapshotting (`serviceDate`); gap-free sequences via row locks |
| 6 | Payments, ledger | Write-side of money | Transactions that must never half-happen; append-only journals; reconciliation |
| 7 | Polish + launch checklist | Safe to use for real | TLS/HSTS, backups you have actually restored, the operational meaning of "done" |

### 6.5 How to explore the running app as we go

```powershell
# Backend with hot reload (stop web/nginx first: docker compose stop web nginx)
.venv\Scripts\python.exe manage.py runserver

# Frontend with hot reload (separate terminal)
cd apps\web ; npm.cmd run dev

# Prove behavior
.venv\Scripts\python.exe -m pytest

# Production-like stack
docker compose up -d --build --wait
```

When following along in the code: `config/urls.py` shows every route;
`config/settings/base.py` shows every cross-cutting decision (auth, throttling,
jobs, logging, the KeyProvider/FileStorage seams); each app's `models.py` holds
its data rules, and its future `serializers.py`/`views.py` hold its API rules.

### 6.6 Deep dive: Docker, nginx, and gunicorn

Phase 0 creates three running containers (`db`, `web`, `nginx`) with one command.
Here is what each one actually is and how they cooperate.

#### Docker — reproducible environments

**The problem it solves:** "works on my machine." Your laptop has Python 3.14
and Windows paths; the future AWS server has neither. Docker packages an
application together with *everything it needs to run* — OS libraries, Python,
pinned dependencies, your code — into an **image**. A **container** is a
running instance of an image. Mental model: image = class, container = object.

- **Dockerfile** = the build recipe, executed top-to-bottom. Each instruction
  (`COPY`, `RUN`, `CMD`) creates a cached **layer**; unchanged layers are reused
  on rebuild. That's why ours installs dependencies *before* copying code —
  changing a line of Python doesn't re-download Django.
- **Our Dockerfile is two-stage**: stage 1 (node) builds the React SPA into
  static files; stage 2 (`python:3.12-slim`) installs WeasyPrint's system
  libraries, pip requirements, code, and the built SPA. Multi-stage keeps
  node/npm out of the final image — smaller, less to patch.
- **`docker-compose.yml`** is the stack manifest: which containers make up the
  app (db, web, nginx), their env vars, port mappings, volumes, healthchecks,
  and startup order (`depends_on` + `condition: service_healthy` — the web
  container waits until Postgres answers `pg_isready`).
- **Service names are DNS names.** Compose creates a private network where
  containers find each other by name — that's why Django's `POSTGRES_HOST=db`
  and nginx's `proxy_pass http://web:8000` work with no IPs anywhere.
- **Volumes = data that outlives containers.** Containers are disposable;
  volumes are persistent mounts. Ours: `pgdata` (the database), `keystore`
  (encryption keys — losing it would make notes undecryptable), `private_media`
  (future client documents). `docker compose down` keeps volumes; `down -v`
  deletes them — never run `down -v` against real data.

#### gunicorn — the production Python web server

**The problem it solves:** `manage.py runserver` is a development server —
auto-reloading, unhardened, meant for one developer's traffic. Python web apps
are served through **WSGI**, the standard interface between a web server and a
Python application: a callable that takes a request environment and returns a
response. Django exposes `config.wsgi:application`; runserver *is* a WSGI
server, just the wrong one for production.

- Gunicorn runs one **master** + N pre-forked **worker processes**
  (`--workers 2` in our compose). Each worker is a fully separate Python
  process — its own memory, its own GIL — so requests genuinely run in
  parallel. 2 workers = 2 simultaneous requests (plenty for a solo practice).
- The master owns the listening socket and just supervises: a crashed worker
  gets replaced. Workers accept a request, run the WSGI call into Django
  (middleware → URL router → view → ORM), and return the response.
- Our container command is `python manage.py migrate --noinput && gunicorn ...`
  — apply pending migrations, then serve — so a fresh environment boots itself
  into a consistent state.

#### nginx — the front door (C, event-driven, not Python)

**The problem it solves:** things that are cheap in C but expensive in Python
shouldn't be done in Python: holding thousands of connections, TLS handshakes,
HTTP parsing, buffering clients on slow connections, serving static files.

- nginx is event-driven: roughly one process per core holds open tens of
  thousands of connections via epoll and never spawns a thread per connection.
- In our config it is a **reverse proxy**: the browser talks to nginx (`:8080`),
  nginx forwards to gunicorn (`web:8000`) and relays responses back. The
  browser never talks to gunicorn directly.
- Headers it injects that Django cares about: `Host`; `X-Forwarded-For` (the
  real client IP — Phase 1's audit log uses it); `X-Forwarded-Proto` (how
  Django knows TLS was used — feeds `SECURE_PROXY_SSL_HEADER` in prod settings).
- **TLS termination is nginx's job** when we deploy (certificates land in its
  config, or an AWS load balancer sits in front). Locally we run plain HTTP;
  the `SECURE_SSL_REDIRECT=1` settings block is what switches the HTTPS posture
  on later. `client_max_body_size 25m` also lives there because uploads pass
  through the front door (nginx's default is 1 MB).
- Phase 0 choice: static assets are served by **whitenoise inside Django**
  rather than by nginx — one source of truth for asset paths; nginx can take
  over at AWS time if performance ever demands it.

#### One request, end to end: `GET http://localhost:8080/api/health/`

```
Browser
  │  GET /api/health/  (host:8080 → compose port map → nginx container :80)
  ▼
nginx ── location / matches ── proxy_pass http://web:8000
  │  (Docker DNS: "web" → web container's IP on the compose network)
  ▼
gunicorn master (shared socket) → an idle worker picks it up
  ▼
WSGI call into Django: middleware chain → URL router →
  core.views.health → psycopg "SELECT 1" over the network to db:5432
  ▼
JSON {"status":"ok","db":"ok"} flows back: gunicorn → nginx → browser
```

Steps 1–2 are nginx's job, 3–4 gunicorn's, and the middle is our Python.
Phases 1+ wrap that middle with sessions, CSRF, and role checks — the front of
the pipe never changes.

#### How the pieces map to our Phase 0 files

| File | What it configures |
|---|---|
| `Dockerfile` | The `web` image recipe (SPA build stage + python runtime stage; `HEALTHCHECK` curls `/api/health/`) |
| `docker-compose.yml` | The stack: services, env vars, port mappings, volumes, healthchecks, startup ordering |
| `nginx/nginx.conf` | The reverse proxy: one `location /` forwarding everything to gunicorn (deliberately *not* serving `media_private` — PHI) |
| `config/wsgi.py` | The entry point gunicorn calls — `config.wsgi:application` in the Dockerfile CMD |

#### Questions a newcomer naturally asks

| Question | Answer |
|---|---|
| Is nginx necessary locally? gunicorn serves :8000 directly | Yes, and we map :8000 for that. nginx is the production rehearsal: the TLS point, connection buffering, and the real entry port. |
| Why Postgres in a container instead of installed on Windows | Parity and disposability: the exact version prod will run, no Windows service pollution, `down -v` gives a clean slate for tests. |
| If I delete containers, is my data gone? | No — that's what volumes are for. Only `docker compose down -v` removes them. |
| What's the difference between dev mode and prod-mode? | Dev: only `db` runs in Docker; you run `runserver` + Vite hot-reload on the host. Prod-mode: the whole stack with gunicorn+nginx — a rehearsal of what AWS will run. |
