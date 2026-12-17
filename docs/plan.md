# Implementation Plan: Mental Health Practice Management Application
**Version 7 — post Phase 6 · 2026-12-12**

**Completed so far:** Phase 0 (Foundation), Phase 1 (Auth/MFA/RBAC/audit),
Phase 2 (Clients/docs/UPI list), Phase 3 (Scheduling/rooms/mode/reopen/recurrence),
Phase 3.5 (Google Calendar push + busy overlay), Phase 4 (Session notes),
Phase 5 (Invoicing), Phase 6 (Payments: statement import with a layout-general
parser, never-blind matching, allocations, refunds, append-only ledger,
reconciliation, analytics). 145 tests, CI green.
**Next: Phase 7 (Polish, hardening, launch prep).**

---

## 0. Scope & Locked Decisions

| Decision | Choice |
|---|---|
| Deployment model | Single-practice internal tool; `orgId` on every model/query so multi-tenant SaaS is possible later without rework |
| Regulatory posture | India-based practice: **dual** — HIPAA-grade controls (audit, encryption, RBAC, minimum-necessary) as the security baseline **and** compliance with India's DPDP Act 2023 (notice & consent, purpose limitation, breach reporting). BAAs do not apply; provider DPA + Indian-region hosting instead |
| Users at v1 | Solo practitioner only; RBAC policy engine still built so limited roles (bookkeeper/VA) are additive later |
| Billing model | Self-pay only; no insurance claims. Primary flow: **per-session UPI payments auto-matched from uploaded bank statements** (Phase 6); invoices/packages remain for batch billing & prepaid bundles. Statements arrive as **Excel** (a sample file will be provided before Phase 6) |
| Session type | Individual 1:1 therapy (appointment : client : practitioner) |
| Backend | Python — Django 5.x + Django REST Framework |
| Frontend | React 18 + Vite + TypeScript SPA (TanStack Query, FullCalendar), served by Django as static files |
| Database | PostgreSQL 16 (`USE_TZ=True`, all timestamps `timestamptz`) |
| Initial hosting | Local-first: Docker Compose (Postgres + gunicorn + nginx). AWS later via config flip — **Indian region (ap-south-1 Mumbai)** for data residency; RDS + S3 + KMS equivalents, no app rewrite |
| Reminders | Not in v1 (additive later: django-q2 scheduler is already wired) |
| Client documents | In v1, stored on local server filesystem (UUID filenames, auth-gated, audited); S3 with SSE-KMS at AWS time |
| Money | Integer minor units everywhere (paise for INR, cents for USD) — no floats |
| Currency | **INR (₹) default; USD supported.** Every amount is an (integer-minor-units, currency) pair. One currency per invoice — never mixed within one; no FX conversion in-app; ledger & reconciliation group by currency; Indian digit grouping (₹1,50,000) in display |

**Deferred (post-v1, all additive):** care-team note sharing, group therapy, reminders (email/SMS), Razorpay/UPI gateway (likely unnecessary once statement matching lands), superbills/insurance claims, two-way Google editing (one-way push + busy overlay lands in Phase 3.5), multi-tenant onboarding, client-facing portal.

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
| Auth | Django sessions + Argon2 hasher + `django-otp` (TOTP MFA) | No third-party identity vendor → one perimeter, no extra DPA. DRF rides Django session cookies |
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
        consentToEmail, consentToText, consentOnFileAt, archivedAt (soft-archive; PII never hard-deleted),
        upiIds (0..n via ClientUpiId {value, label} — clients pay from personal/
               spouse/work accounts; the Phase 6 matcher checks ALL of them),
        defaultRateMinor?, defaultCurrency (INR|USD, org default INR)

ClientDocument: client, kind (INTAKE|CONSENT|OTHER), originalFilename,
                storedName (UUID), contentType, size, uploadedAt        # private dir, auth-gated access, DOC_VIEWED audited

Resource: org, type (ROOM|EQUIPMENT|MATERIAL), name, capacity, requiresBooking
ResourceAvailabilityRule: resource, weekday, startTime, endTime,         # local time + org tz
                          validFrom, validUntil, blackout(bool)

RecurrenceSeries: org, rrule (RFC-5545 string), timezone (IANA),
                  horizonUntil (instances materialized to here)

Appointment: org, seriesId?, client, practitioner,
             mode (ONLINE|OFFLINE — telehealth vs in-person; ONLINE books no room,
                   OFFLINE may be created WITHOUT a room = roomPending state,
                   the room is assigned later by the owner and re-validated),
             meetingUrl? (video link, ONLINE sessions only),
             googleEventId? (Phase 3.5: the mirrored Google Calendar event),
             startTz, endTz (timestamptz), durationMin,
             bufferedStart, bufferedEnd (shadow columns for constraint),
             status (SCHEDULED|CONFIRMED|COMPLETED|CANCELED|NO_SHOW),
             cancelReason?, canceledAt?, canceledBy?, logisticsNote?, version (optimistic lock)
AppointmentResource: appointment × resource, qty    # empty for ONLINE; empty while roomPending

SessionNote: org, appointment (1:1 unique), client, author,
             status (DRAFT|SIGNED), contentEncrypted (bytes), contentKeyRef,
             signedAt?, signedBy?, version (optimistic lock on drafts)
NoteAddendum: note, contentEncrypted, author, createdAt

PackagePurchase: org, client, name, sessionsTotal, sessionsUsed, unitPriceMinor, currency, invoiceId?

Invoice: org, number (unique, sequential, assigned at ISSUED), client,
         status (DRAFT|ISSUED|PARTIAL|PAID|VOID), issueDate, dueDate,
         subtotal, total (persisted snapshots, minor units), currency (INR|USD — one per invoice, never mixed), voidedAt?, voidReason?
InvoiceLineItem: invoice, appointmentId?, serviceDate (snapshot — survives reschedule),
                 description, quantity, unitPriceMinor, totalMinor,
                 packagePurchaseId?, kind (SESSION|PACKAGE|CUSTOM)

Payment: org, client, amountMinor, currency (INR|USD), method (UPI|CARD|CASH|CHEQUE|OTHER),
         receivedAt, referenceNo? (UPI ref / cheque no), statementEntry? (1:1 when matched), recordedBy
Allocation: payment × invoice, amountMinor                # partials & multi-invoice
Refund: payment, amountMinor, reason, refundedAt

BankStatement: org, uploadedFile (private storage), sha256 (dedupe),
               dateRange, currency, importedAt, createdBy
StatementEntry: statement, date, amountMinor, currency, rawNarration,
                parsedPayerName?, parsedUpiId?,
                upiReferenceNo (unique — dedupe key; UPI txn ids are globally unique),
                matchStatus (UNMATCHED|SUGGESTED|MATCHED|IGNORED), payment? (1:1 once linked)

LedgerEntry (APPEND-ONLY): org, entryDate, client, invoiceId?,
             type (CHARGE|PAYMENT|REFUND|CREDIT|ADJUSTMENT), amountMinor (signed), currency (INR|USD), memo?, createdBy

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
# ONLINE sessions carry no room rows, so resource constraints simply don't bind
# them — only the practitioner constraint applies to both modes.
# An OFFLINE session may start life with NO room (roomPending): assigning a
# room later runs the same constraint — if the room is taken by then, the
# assignment gets a clean 409 and another room must be chosen.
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
1. Hosting in an Indian cloud region (e.g., AWS ap-south-1 Mumbai) with encryption at rest; BAAs do not apply under DPDP — sign the provider's DPA instead. If reminders ever ship, review the email/SMS provider's data terms too.
2. MFA enforced on the owner account; argon2 active; session timeouts set.
3. Audit log verified append-only; note-read auditing demonstrated.
4. Note encryption live; key-rotation procedure documented/tested.
5. Backup + documented restore drill completed at least once.
6. Prod checklist: `DEBUG=False`, ALLOWED_HOSTS, HSTS/TLS, secure cookies, throttling on auth, `pip-audit` in CI.
7. Django admin locked to owner account (consider IP allowlist).
8. Written retention policy: archive-only for client records (Indian medical-record norms require retaining clinical records ≈3 years; DPDP erasure requests are therefore met by archiving, not deleting); document staff-access procedure.
9. Dev/staging only ever runs synthetic seed data (`seed_demo` management command) — PHI never leaves production.

### DPDP Act 2023 (India) obligations — on top of the HIPAA-grade controls above

| Obligation | How this design meets it |
|---|---|
| Notice + verifiable consent | Per-client `consentOnFileAt` + consent flags must reference a real signed/acknowledged notice (uploaded as a `ClientDocument`); consent purposes written into that notice |
| Purpose limitation | Role-scoped serializers: billing never receives note content; every module reads only what its role needs — the enforcement matches the obligation |
| Data-principal rights (access/correction) | Owner-mediated export & correction via API/admin; documented response process |
| Erasure | Met by **archive, not delete** (medical-record retention outranks erasure for clinical data); non-clinical artifacts past retention can be purged on request |
| Breach reporting | Written runbook: notify the Data Protection Board + affected clients without delay; the append-only audit log is the evidence base |
| Significant Data Fiduciary duties (health data may be notified) | Be ready: designated DPO contact + annual audit if notified; the audit/consent machinery is built to satisfy it |

Hosting region: ap-south-1 (Mumbai) keeps data residency prudent and clear of any future transfer restrictions.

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
**Build:** `clients/` CRUD + search (debounced server-side), consent flags (`consentToEmail/Text`, `consentOnFileAt`), emergency contact, soft-archive, `ClientDocument` upload/view via auth-gated streaming view (UUID names in `media_private/`, `DOC_VIEWED` audited), PII-view audit on profile. Client profile also gains `upiId` (the Phase 6 statement-match key) and default rate + currency (INR/USD) as per-client billing defaults.
**Verify:** upload + view a doc (log shows the access); file not reachable via static URL guess; archived client hidden from default lists, reachable via flagged search; audit shows profile views.

### Phase 3 — Scheduling & resources (wk 3–5) — largest phase
**Build:** `resources/` (types, capacity, availability rules + blackouts); `scheduling/` (appointment CRUD incl. **mode ONLINE/OFFLINE** — booking dialog toggle, ONLINE = no room + optional meeting link, mode switchable per-session at any time while active (switching to online frees the room; back to offline = roomPending), OFFLINE = room optional at creation: without one the session is **roomPending** — amber "room needed" badge on the calendar event until a room is assigned, then the badge becomes the room name; a **"Room needed" card on the Today page** lists upcoming un-roomed OFFLINE sessions as the active reminder and **deep-links to the session's day**; assigning a room later re-validates conflicts; mode-specific client rates are a future option), reschedule, cancel w/ reason, CONFIRMED/NO_SHOW, **reopen** (canceled/no-show/completed → SCHEDULED, audited; the room is given back if still free, else the session reopens roomPending with a note), buffered shadow columns + `ExclusionConstraint` (practitioner + each bookable resource), `RecurrenceSeries` (`dateutil.rrule` + `zoneinfo`), django-q2 materialization job (daily horizon extension), occurrence-vs-series edit semantics; React FullCalendar week/day grids with conflict errors rendered inline.
**Verify:** two browsers submit same slot concurrently → exactly one 409; weekly 15:00 series across Nov DST stays 15:00 local; 10-min buffer blocks back-to-back; blackout windows reject; cancel one occurrence leaves the series intact; "this and following" forks the series; **ONLINE session books with no room and no room-conflict, but still collides with the practitioner; an OFFLINE session created without a room shows the room-needed badge and appears on the Today card; assigning it a room 409s if that room is already taken; the calendar shows the room name once booked.**

### Phase 3.5 — Google Calendar connection (~4 days, after Phase 3)
**Direction:** one-way push (app → Google) + read-only busy overlay (Google → app).
Full two-way editing stays post-v1 — Google has no edit webhooks, so true
two-way means polling + conflict resolution for little solo-practice gain.

**Build:**
- OAuth 2.0 for your single account (consent screen in your Google Cloud project; scopes: `calendar.events` for push, `calendar.readonly` for the overlay, **and `userinfo.email`** to identify the account — without the email scope, the token exchange succeeds but the userinfo call fails with 401). The refresh token is stored **encrypted via the KeyProvider seam** — the same envelope encryption as session notes (AES-GCM + nonce prefix in `core/crypto_fields.py`).
- **Push:** appointment create/update/delete mirrors to your chosen Google calendar via the Calendar API (django-q2 job via a dedicated `worker` container in compose; backoff on 429/5xx; a nightly reconciliation sweep at 4:45 AM heals drift). ONLINE events attach the meeting link; OFFLINE events carry the room in the location field. `googleEventId` on the appointment tracks the mirror. Event titles carry client names — recorded as a deliberate DPDP choice; an initials-only mode stays one setting away. Canceled sessions DELETE their Google event; reopened ones re-create it.
- **Overlay:** the booking dialog and calendar show your Google busy times as soft "personal — from Google" background blocks (FC `display: "background"`) that **warn** on overlap via a confirm dialog but never hard-block practice bookings.
- **"Open in Google Calendar" link:** on the calendar toolbar (feature branch `feature/open-in-google-calendar`) — a link that opens the mirrored Google Calendar in a new tab.
- **Settings page:** Connect/Disconnect buttons, account email display, initials-only toggle, and a setup guide when not configured.
- **Worker service:** `docker-compose.yml` gains a `worker` container running `manage.py qcluster` — processes Google pushes + scheduled jobs. Uses the same keystore volume as web.
- **Seed:** `--with-appointments` flag (off by default — fake sessions are never auto-created).
**Verify:** create/edit/delete an appointment → the Google event appears/updates/disappears (checked live against your account); a Google busy slot shows in the booking dialog and warns but doesn't block; revoking + reconnecting the token works; tokens at rest are ciphertext.

**Debugging lessons from Phase 3.5 (for future sessions):**
- Google OAuth `access_denied` → add your email as a **test user** on the OAuth consent screen (Audience → + Add users)
- 401 on userinfo after successful token exchange → missing `userinfo.email` scope
- nginx 502 after `docker compose up --build` → the web container got a new IP; `docker compose restart nginx` re-resolves DNS
- django-q2 ORM broker requires the **lowercase `"orm"`** setting key (not `"ORM"`)
- cron-type q2 schedules require `croniter` in requirements
- AESGCM.encrypt does NOT prepend the nonce — store it yourself (`nonce + ciphertext`)
- The worker inherits the web image's HTTP healthcheck — override with a process check in compose

### Phase 4 — Session notes (wk 5–6)
**Build:** `notes/` — note per appointment (1:1), template support (SOAP/free-form), draft autosave, optimistic `version`; **sign → immutable** (app guard + DB trigger belt-and-braces); corrections via addenda; envelope encryption (pluggable KeyProvider); `NOTE_VIEWED / NOTE_BREAK_GLASS_VIEWED / NOTE_EDITED / NOTE_SIGNED` audit entries; role-scoped serializers guarantee content absent from non-author payloads.
**Verify:** raw API response for a low-priv role contains no note field; signed-note edit rejected; two-tab draft edit → second save 409 + reload; addendum renders beneath signed note; DB dump text editor shows ciphertext.

### Phase 5 — Invoicing (wk 6–7)
**Build:** `billing/` — invoice from unbilled-completed-sessions picker, line items with `serviceDate` snapshots, custom items, package purchases; draft (editable) → ISSUED (gap-free numbering via `select_for_update` counter) → VOID (reason, audited); `PARTIAL/PAID` derived logic stubbed + unit-tested now; WeasyPrint PDF via q2 job; `appointment.canceled` → warning banner on open invoices.
**Verify:** 3-line invoice sums exact in cents; void draft then issue → no numbering gap/reuse; reschedule-then-invoice shows original service date; PDF renders; cancel-with-open-invoice prompts keep/void/credit.

### Phase 6 — Payments, bank-statement matching & ledger (wk 7–9)
**Build:**
- **Statement import:** upload the bank's **Excel statement** (openpyxl; a sample file will be provided before Phase 6 so the parser matches the real layout) → parse rows into `StatementEntry` (date, amount+currency, raw narration, parsed payer name, parsed UPI id, unique UPI reference no = dedupe key).
- **Matching engine:** exact `upiId` vs client → auto-link (high confidence); name-fuzzy + amount + date-window → suggestion needing your OK; everything else → review queue. **Never blind auto-link.**
- **Link to sessions:** a matched entry creates a Payment tied to *that specific session* (or split across several sessions when one UPI payment covers many); Payment + Allocation + LedgerEntry in ONE transaction.
- **Re-link:** move an entry's payment to a different session anytime — audited (`STATEMENT_RELINKED`); ledger corrections are new entries, never edits.
- **Manual payments** (cash/card/cheque) still recordable alongside statement-matched UPI; refunds reverse allocations; balances always derived.
- **Advance payments & credit balance:** a payment recorded with NO allocation = client credit (a `CREDIT` ledger entry). The client card shows the credit balance and "≈ N paid sessions" at the client's default rate, so prepayment is visible at a glance; completing a session offers to consume one paid session (tying the payment to that appointment for reconciliation). Formal prepaid packages (Phase 5) remain for bulk purchases — both coexist.
- **Multi-currency:** INR default, USD supported; one currency per invoice, no in-app FX; ledger, reconciliation and client statements group by currency; Indian digit grouping (₹1,50,000) in display.
- **Reconciliation report:** ledger sums == payments − refunds, per currency; plus an unmatched-entries review list and per-client statement with running balance.

**Verify:** upload a sample statement → N auto-linked, M suggested, K left for review; one ₹3,000 entry splits across two ₹1,500 sessions; re-link moves a payment and leaves an audit row; re-uploading the same statement dedupes by UPI reference; a USD payment against an INR invoice is refused; reconciliation ties per currency; SIGKILL mid-payment never leaves payment-without-ledger (same tx).

### Phase 7 — Polish, hardening, launch prep (wk 8–9)
**Build:** dashboard (today's schedule, unsigned notes, outstanding balances, room utilization), settings (org tz/currency, buffer defaults, cancellation-fee policy), performance pass (calendar indexes, pagination), the §3 "before real data" checklist walked and signed, backup/restore drill, admin runbook + staff onboarding doc. Optional: AWS deployment (config flip) if ready.
**Verify:** 6 months × 5-clinician-equivalent seeded data → calendar < 1 s; restore drill recovers to a chosen point; full checklist signed off; IDOR spot-check (guessed UUIDs from another org unreachable).

---

## 5. Future enhancements (all additive — no schema surgery)

1. **Limited staff logins** (bookkeeper/VA): roles already in the policy engine; add tailored screens.
2. **Reminders**: q2 scheduled jobs + SMS/WhatsApp providers (review their DPDP data terms) honoring consent flags.
3. **Razorpay/UPI gateway** (optional) — the upgrade path for item 9.
   - **What it adds:** *instant confirmation* (webhook → Payment + Allocation, signature-verified, idempotent by event id); **cards/netbanking/wallets including international cards** — a client without an Indian bank account cannot pay a `upi://` link, which is the only *hard* requirement for a gateway; API refunds from inside the app; hosted payment pages; dashboard/dispute tooling.
   - **What it costs:** UPI fees ~0% (NPCI rule) but cards ~2–3% + GST; money settles T+1/T+2 instead of landing in the bank instantly (the gateway speeds up *confirmation* while slowing down the *money*); business KYC + a third-party dependency in the booking path; gateway becomes a DPDP data processor.
   - **Decision rule:** build the no-gateway flow first. Adopt the gateway only when instant confirmation matters at scale **or** a client must pay by card. Additive either way — a gateway payment just arrives by webhook instead of by statement match. Even with a gateway, bank-statement reconciliation stays worthwhile: gateway records and bank balance differ by settlement timing.
4. **Group therapy**: appointment-participant join table; per-participant notes/billing.
5. **Care-team note sharing**: `CareTeamAssignment` model + policy change.
6. **Superbills**: additive invoice variant with client insurance fields.
7. **Two-way Google editing** (out of v1): the push + busy overlay land in Phase 3.5; letting Google *edit* practice sessions in return needs polling + conflict resolution — revisit only if genuinely needed.
8. **Multi-tenant SaaS**: orgId already everywhere; add onboarding + plan billing.
9. **Client self-booking with UPI payment — no gateway required.** Design sketch:
   - Practitioner shares a booking link (WhatsApp/email). A **public page** lets the client pick an open slot; the public endpoint exposes free times only — no names, no PHI.
   - Selecting a slot creates a **hold**: an appointment row with status `PENDING_PAYMENT`, added to the exclusion constraint so the slot is blocked for others, with an expiry (e.g., 24 h; a q2 job auto-releases expired holds). Organization gains a `upiId` setting (the practice's payment VPA).
   - The "Pay ₹X to confirm" button generates a **UPI deep link** (`upi://pay?pa=<practice-vpa>&pn=Practice&am=1500.00&cu=INR&tn=<booking-ref>`) — the client's UPI app opens pre-filled. No gateway, zero fees, and the app never touches payment credentials (no PCI scope at all).
   - **Confirmation is asynchronous by design:** the booking reference rides in the UPI narration; when the next Excel statement is imported, the statement matcher auto-confirms the slot (reference match outranks name/amount matching; those remain the fallback if a bank truncates the remark). The practitioner can also tap "confirm" manually on seeing the credit in the bank app.
   - Abuse guards: public-endpoint rate limits, max concurrent holds per phone number, hold expiry, abandoned-hold policy.
   - Verdict: fully achievable without a gateway. A gateway (or an Account Aggregator feed) only earns its keep if *instant* click-time confirmation is ever demanded — and it stays additive either way.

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
| 1 ✅ | Login, MFA, roles, audit | Security before any data exists | Cookies/sessions/CSRF — how web auth actually works; one enforcement point for permissions; append-only audit as a design pattern |
| 2 ✅ | Clients CRUD + private documents + multi-UPI | The simplest real module, end to end | The classic loop — list/detail/create/edit forms in React over a DRF API; private file handling; role-scoped payload shapes |
| 3 ✅ | Calendar, rooms, recurrence, mode toggle, reopen | The domain heart; hardest data modeling | DB-level exclusion constraints; timestamptz vs wall-clock time; background jobs (recurrence materialization); interactive UI over complex state |
| 3.5 ✅ | Google Calendar push + busy overlay + "Open in Google Calendar" link | The practitioner sees sessions on their phone | OAuth consent flows; encrypted token storage; async workers; freebusy API; timezone-aware event mirroring |
| 4 ✅ | Session notes | The most sensitive data | Encryption by construction (envelope keys), immutability after signing, auditing every read |
| 5 ✅ | Invoices, packages | Read-side of money | Derived vs stored state; snapshotting (`serviceDate`); gap-free sequences via row locks |
| 6 ✅ | Payments, bank-statement matching, ledger | Write-side of money | Transactions that must never half-happen; append-only journals; reconciliation; parsing real-world data with a review queue |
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

### 6.7 Deep dive: how the two-factor (TOTP) works

TOTP = a **shared secret + the clock**. At enrollment the server generates a
random 160-bit secret and hands it to the phone exactly once (inside the QR's
`otpauth://` URI). From then on, both sides compute the same 6-digit code
independently:

```
code = HMAC-SHA1(secret, floor(unix_time / 30))  →  mod 1,000,000
```

No network, no SMS — the server *recomputes* and compares. The QR code is
just transport for the secret; `accounts/tests/test_totp.py` implements the
same algorithm in ~20 readable lines.

The login flow is a three-state machine:

```
anonymous ─(password)→ authenticated, UNVERIFIED ─(correct TOTP)→ VERIFIED
                              │
                              ▼  only /api/auth/* reachable — VerifiedApiMiddleware
                                 gates every other /api/ route with 403
```

- **First login:** server creates a device `confirmed=False` and returns
  enrollment materials (secret + QR URI); the first correct code confirms the
  device and it stays for future logins.
- **Later logins:** password step returns `mfa_required`; confirmed devices
  are tried.
- `django_otp.login()` stores the verified device id in the session;
  `OTPMiddleware` re-validates it every request — so deleting a device revokes
  its sessions (that's how the Phase 1 test enrollment was cleaned up).
- **Throttling** (built into django-otp): a failed code locks the device
  briefly with escalating waits; a small drift window tolerates adjacent
  30-second steps (a code from 5 minutes out fails).
- The secret crosses the network exactly once, at enrollment — the reason
  production must be behind TLS.
- **Known gap until Phase 7 hardening:** a lost phone means manual recovery
  (delete the device via Django admin, re-enroll on next login). Backup
  codes are a small future add.

---

## 7. End-to-End Flows (as discussed with the owner)

### 7.1 A session from first phone call to paid invoice

```
add client ─▶ book appointment ─▶ session ─▶ COMPLETED ─▶ [unbilled pool]
                    │                                            │
                    ├─ NO_SHOW ──── (bill or not: your call) ────┤
                    └─ CANCELED ───(warn if invoiced: keep/void/credit)
                                                                 ▼
                              DRAFT ₹450 ──Issue──▶ #0007 ISSUED (immutable)
                                                                 │
                  Payment ₹200 ─▶ Allocation ─▶ PARTIAL (₹250 left)
                  Payment ₹250 ─▶             ─▶ PAID
                  Refund  ₹50  ─▶             ─▶ balance back up
```

With UPI statements (Phase 6): payments arrive as **Excel rows** the matcher
links to their specific session — one UPI payment can split across several
sessions, and re-linking is allowed and audited. Invoices remain for
packages and any batch-billed clients.

Standing rules: v1 is **staff-driven** (clients never log in — the
self-booking link is future item §5.9); cancel/no-show never cascade into
money automatically; balances are always derived
(`total − Σ allocations + Σ refunds`); every money event writes an
append-only ledger entry in the same transaction.

### 7.2 The self-booking payment loop (future — §5 item 9, no gateway)

```
booking link ─▶ client picks an open slot ─▶ PENDING_PAYMENT hold (24h expiry)
     ─▶ "Pay ₹X" → upi://pay?...&tn=booking-ref ─▶ client's UPI app ─▶ bank credit
     ─▶ Excel statement imported ─▶ matcher finds booking-ref ─▶ slot CONFIRMED
       (manual shortcut: practitioner sees the credit in the bank app and taps confirm)
```

---

## 8. Session Log & Handoff (for the next build session)

*Written at the close of the Phase 6 build session (2026-12-12).*

### 8.1 Current state

| Item | State |
|---|---|
| **Phases complete** | 0, 1, 2, 3, 3.5, 4, 5, 6 |
| **Tests** | 145 passing + 2 PDF-gate tests (skip without WeasyPrint; CI installs it) |
| **Docker** | 4 containers: db, web, worker, nginx |
| **Git** | main (Phases 4–6 committed locally, not yet pushed) |
| **Billing tab** | Three sub-views: **Invoices** (Phase 5 surface), **Statements & payments** (upload → auto/suggest/review queue → link/ignore → per-client payment index → allocate across invoices / refunds / manual payments, plus a **Rescan button** that re-runs exact-VPA matching over open entries so UPI ids added later still pick their entries up), **Analytics** (weekly/monthly money-in bars, reconciliation tie-out, outstanding balances, method mix, future-viz recommendations) |
| **Statement import guards** | Amount band in Settings (out-of-band credits import as ignored — never silently dropped); a reference already on a recorded payment blocks auto-link and refuses manual duplicates; one VPA belongs to one client (registration 409); re-link refuses payments that still have allocations |
| **Statement parser** | Layout-general: keyword-scored header detection, metadata above the table preserved, separate debit/credit or single amount columns, Indian amount/date formats, masked-VPA handling, `Chq./Ref.No.`/UTR as dedupe key; .xls (xlrd) + .xlsx (openpyxl) |
| **Money rules** | Payment + Allocation + LedgerEntry in ONE transaction; ledger append-only at two layers (model guards + PG triggers); only exact registered-VPA matches auto-link — everything else waits for review; reconciliation ties per currency |
| **Next** | **Phase 7 - Polish, hardening, launch prep** |
| **Practice library (post-phase addition)** | The **Resources tab works**: flat topic folders of uploaded PDFs (private storage, streamed inline through an authenticated view, PDF-only + 20MB guards) and video/web links; folders refuse non-empty deletes; `library.view`/`library.manage` policy actions for practitioners/owner, front desk 403 |

### 8.2 How to start the next session

Reference docs/plan.md in your first prompt. Say: *"I'm building a mental health practice management app - read docs/plan.md and continue with Phase 7 (Polish, hardening, launch prep)."*

### 8.3 Key decisions from the Phase 6 session

| Decision | Rationale |
|---|---|
| Parser is layout-general, not bank-specific | Header rows found by keyword scoring, columns mapped by role, metadata lines above the table preserved verbatim — bank format drift lands in the review queue instead of crashing imports |
| This bank masks VPA fronts (`**********EYAR@OKHDFCBANK`) | The strict extractor disqualifies any VPA abutting `*` — the address is unknowable; matching rides on payer names + the unique Ref.No. instead. Unmasked dash-containing VPAs also refuse to auto-match (dash ≠ segment separator is undecidable) — conservative beats wrong |
| Never blind auto-link | Only exact matches against a client's REGISTERED VPA create payments automatically; name similarity produces a SUGGESTION needing an OK; everything else waits in the queue (plan §4 rule) |
| Void guard uses net applied money, not balance | Refunds re-open balances, so `balance > 0` would refuse voiding fully-refunded invoices forever; net allocations (− their refunds) is the truthful "money still applied" test |
| CHARGE on issue, ADJUSTMENT reversal on void | The ledger is the full client statement; issuance and voiding both land on it in the same transactions. Migration 0004 backfilled the pre-Phase-6 issued invoice |
| Re-link corrections are append-only | Moving an entry's payment to another client writes undo/redo ADJUSTMENT rows — the original PAYMENT row is never edited (plan §6: ledger corrections are new entries) |
| Analytics are hand-rolled SVG | One small BarChart component, no chart dependency; recommendations for future visuals are listed on the Analytics tab itself |
| `.xls` needs xlrd; openpyxl for `.xlsx` | Both now in requirements/base.txt; the parser sniffs the OLE2 magic bytes rather than trusting file extensions |

### 8.4 Debugging log (so it's never repeated)

| Error | Root cause | Fix |
|---|---|---|
| Google OAuth 403 access_denied | Owner not registered as a test user | OAuth consent screen -> Audience -> + Add users |
| 401 on userinfo | Missing userinfo.email scope | Added to SCOPES in google_sync/oauth.py |
| nginx 502 after rebuild | Web container got new IP; nginx cached old DNS | docker compose restart nginx |
| django-q2 worker won't start | Q_CLUSTER used uppercase "ORM"; django-q2 reads lowercase "orm" | Fixed the setting key |
| q2 cron schedules fail | croniter package not installed | croniter>=3.0 in requirements |
| AESGCM InvalidTag | AESGCM.encrypt() does NOT prepend the nonce | core/crypto_fields.py: store nonce + ciphertext |
| Worker "unhealthy" | Inherited gunicorn's HTTP healthcheck | Override with a process check in compose |
| Seed crashes on weekends | Room A's Mon-Fri windows reject Saturday bookings | Past-session seeds use Room B (no rules) |
| Recurrence tests break on date change | Hardcoded Tuesday; "7 days from now" hit Wednesday | Tests derive weekday from the start date |
| timezone.utc removed in Django 5.x | Used dj_timezone.utc | Use datetime.timezone.utc |
| Host can't decrypt Google tokens / notes (KeyError on key ref, or silent empty busy overlay from host-run code) | Two keystores: the host venv uses repo `.secrets/`, containers use the `keystore` Docker volume — data encrypted inside the stack carries volume-store key references the host store lacks | Run encryption-backed flows inside the stack (`docker compose exec web …`), or copy the volume keystore to `.secrets/` before host-runserver dev; tests use their own isolated keystore |
| Google busy overlay empty on the calendar in UTC+ timezones (IST), while the booking dialog's overlap warning worked | `api/google.ts fetchBusy` (and `listAppointments`) interpolated raw ISO timestamps into the query string; FullCalendar's `startStr` carries the browser offset (`+05:30`) and a raw `+` decodes as a space server-side → Google freebusy 400 → BusyView swallowed it → `[]`. Masked by: the dialog path using `toISOString()` (Z-format, no `+`), the appointments feed silently falling back to its default −7d..+31d window, and tests that only used Z-format windows | `encodeURIComponent` at both call sites; BusyView now validates the window (`parse_datetime`) and returns a visible 400 instead of querying Google with garbage. Regression tests: raw `+` → 400 with Google never called; `%2B05:30` arrives intact |
| Busy overlay styling | Phase 3.5 already styled bg blocks (gray hatch at base.css ~597); an amber `.ev-busy` restyle was added later as polish — the "missing CSS" diagnosis at the time was wrong, the encoding bug above was the real cause | Keep both styles; the legend under the calendar explains the hatch |
| Statement amounts with thousands separators parsed as None | `Decimal("1,500.00")` raises — bank formats use grouping commas | statement_parser.AMOUNT_NOISE strips `₹`, `Rs`, `Dr/Cr`, commas, dashes and spaces before to_cents |
| dateutil with dayfirst=True scrambles ISO dates (`2026-11-04` → 11 April) | dayfirst applies to ISO strings too | parse ISO with `date.fromisoformat` first; dayfirst only as the fallback for `dd/mm/yy`-style strings |
| Naive VPA regex swallowed the payer name (`MENON-rohit.m@okicici`) | `[\w.\-]` includes the dash, so the greedy match started inside the name segment | strict extraction operates on the dash-delimited segment containing `@`; unmasked dash-VPAs refuse to auto-match (review queue) rather than risk a wrong match. This bank also masks VPA fronts (`**********EYAR@OKHDFCBANK`) — any VPA abutting `*` is disqualified |
| Statement format detected by file extension | Indian banks export real OLE2 `.xls` (openpyxl can't read it); HTML-disguised `.xls` files exist | sniff the OLE2 magic bytes → xlrd for `.xls`, openpyxl for `.xlsx`; `xlrd>=2.0` + `openpyxl>=3.1` in base.txt |

### 8.5 What to do before the next session

1. **Push the commits** - `git push` when ready (Phases 4–6 are committed locally on main)
2. **Import your real statement** - Billing → "Statements & payments" → ⬆ Import: your `Minu account statement.xls` is already imported (60 entries, Nov 1–Dec 12, all in the review queue — this bank masks VPAs). Set an amount band in Settings (e.g. ₹500–₹5,000) to keep big transfers and junk out of the queue on future imports; **add a client's real UPI id and press ↻ Rescan** to see newly-registered ids pick their entries up
3. **Walk the money loop** - link an entry → see the payment + credit; "Allocate…" across issued invoices (the Priya/Rohan demo invoices from Phase 5 are issued and outstanding); refund one; watch Analytics move and Reconciliation stay green
4. **Try the Analytics tab** - weekly/monthly money-in bars appear once payments exist; the "Worth adding next" card lists the recommended future visualizations
5. **Build your library** - Resources tab: create folders per topic, upload PDFs (open inline), add video links — deleting a folder refuses while it holds items
5. **Demo data with Google connected (safe):** the `--with-demo-week` flag seeds past-only sessions + notes that the nightly sweep structurally ignores (it only re-pushes ACTIVE appointments). The creation pushes still enqueue, so: `docker compose stop worker` → `docker compose exec web python manage.py seed_demo --with-demo-week` → purge the queue (`docker compose exec web python manage.py shell -c "from django_q.models import OrmQ; OrmQ.objects.all().delete()"`) → `docker compose start worker`. Idempotent via the `demo-seed` logistics marker; safe alongside real data
6. **Change the dev password** - still practice-dev-1; change via Django admin (/admin)
7. **Reference docs/plan.md in your next session's first prompt** - it contains the full architecture, schema, compliance, roadmap, and this handoff
