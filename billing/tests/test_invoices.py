"""Phase 5 verification gates (plan §4):

- 3-line invoice sums exact in cents
- void draft then issue → no numbering gap/reuse
- reschedule-then-invoice shows the original service date
- cancel-with-open-invoice warns (never cascades)
- no-shows billable; role gates; double-billing rejected; re-bill after void
- PARTIAL/PAID derivation stubbed + unit-tested
"""

from __future__ import annotations

from audit.models import Action, AuditLog
from billing.services import derive_status
from scheduling.models import Appointment, AppointmentStatus
from scheduling.services import transition_status

INVOICES = "/api/billing/invoices/"
UNBILLED = "/api/billing/unbilled/"


def audit_rows(action: str, entity_id) -> int:
    return AuditLog.objects.filter(action=action, entity_id=str(entity_id)).count()


def make_invoice(api, client, items, **extra):
    payload = {"client_id": client.pk, "items": items, **extra}
    resp = api.post(INVOICES, payload, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()


def session_item(session, **extra):
    return {"kind": "SESSION", "appointment_id": session.pk, **extra}


# --------------------------------------------------------------------------- #
# Exact money
# --------------------------------------------------------------------------- #


def test_three_line_invoice_sums_exact_in_minor_units(owner, make_client, make_session):
    api, user = owner
    client = make_client()  # default rate: ₹1,500.00 = 150000 paise
    sessions = [make_session(user, client, days_ago=-i - 1) for i in range(3)]

    invoice = make_invoice(
        api,
        client,
        [session_item(s) for s in sessions]
        + [
            {
                "kind": "CUSTOM",
                "description": "Worksheet materials",
                "quantity": 2,
                "unit_price_minor": 5000,
            }
        ],
    )

    # integer arithmetic, exact: 3 × 150000 + 2 × 5000 — never a float
    assert invoice["total_minor"] == 3 * 150000 + 2 * 5000
    assert invoice["subtotal_minor"] == invoice["total_minor"]
    assert invoice["total_display"] == "₹4,600.00"  # 460000 paise, Indian grouping
    custom = next(line for line in invoice["line_items"] if line["kind"] == "CUSTOM")
    assert custom["total_minor"] == 10000
    session_lines = [line for line in invoice["line_items"] if line["kind"] == "SESSION"]
    assert all(line["service_date"] for line in session_lines)  # snapshots present


# --------------------------------------------------------------------------- #
# Numbering: gap-free, no reuse
# --------------------------------------------------------------------------- #


def test_voided_draft_never_took_a_number_and_issue_is_gap_free(owner, make_client, make_session):
    api, user = owner
    client = make_client()

    a = make_invoice(api, client, [session_item(make_session(user, client))])
    b = make_invoice(api, client, [session_item(make_session(user, client))])

    # void the draft before it was ever issued → it never consumes a number
    assert (
        api.post(f"{INVOICES}{a['id']}/void/", {"reason": "wrong rate"}, format="json").status_code
        == 200
    )

    issued_b = api.post(f"{INVOICES}{b['id']}/issue/", {}, format="json").json()
    assert issued_b["number"] == "0001"

    c = make_invoice(api, client, [session_item(make_session(user, client))])
    issued_c = api.post(f"{INVOICES}{c['id']}/issue/", {}, format="json").json()
    assert issued_c["number"] == "0002"  # no gap, no reuse of voided drafts

    a_fresh = api.get(f"{INVOICES}{a['id']}/").json()
    assert a_fresh["number"] == "" and a_fresh["status"] == "VOID"
    assert a_fresh["void_reason"] == "wrong rate"

    # issuing twice is a conflict
    assert api.post(f"{INVOICES}{b['id']}/issue/", {}, format="json").status_code == 409
    assert audit_rows(Action.INVOICE_ISSUED, b["id"]) == 1


# --------------------------------------------------------------------------- #
# Snapshots and the canceled-session warning
# --------------------------------------------------------------------------- #


def test_reschedule_keeps_original_service_date(owner, make_client, make_session):
    api, user = owner
    client = make_client()
    session = make_session(user, client, days_ago=-10)
    invoice = make_invoice(api, client, [session_item(session)])
    original = next(line for line in invoice["line_items"])["service_date"]

    # reschedule the session a week later (same row, id preserved)
    from datetime import timedelta

    Appointment.objects.filter(pk=session.pk).update(
        start_at=session.start_at + timedelta(days=7),
        end_at=session.end_at + timedelta(days=7),
    )

    fresh = api.get(f"{INVOICES}{invoice['id']}/").json()
    assert fresh["line_items"][0]["service_date"] == original  # snapshot survives


def test_cancel_with_open_invoice_warns_but_never_cascades(owner, make_client, make_session):
    api, user = owner
    client = make_client()
    session = make_session(user, client)
    invoice = make_invoice(api, client, [session_item(session)])
    assert api.post(f"{INVOICES}{invoice['id']}/issue/", {}, format="json").status_code == 200

    # the session is invoiced while completed, then reopened and canceled —
    # the app's real path for this edge case (completed→canceled is not a
    # legal transition; reopen first, same row id, invoice link intact)
    from scheduling.services import reopen_appointment

    reopened, _ = reopen_appointment(Appointment.objects.get(pk=session.pk), actor=user)
    transition_status(
        Appointment.objects.get(pk=session.pk),
        AppointmentStatus.CANCELED,
        actor=user,
        cancel_reason="Client unwell",
    )

    fresh = api.get(f"{INVOICES}{invoice['id']}/").json()
    assert fresh["status"] == "ISSUED"  # nothing cascaded silently
    assert fresh["has_canceled_sessions"] is True  # the warning surfaced

    # the canceled session is NOT offered for (re)billing
    ids = [row["id"] for row in api.get(UNBILLED).json()]
    assert session.pk not in ids

    # the owner decides: voiding with a reason is audited
    voided = api.post(
        f"{INVOICES}{invoice['id']}/void/", {"reason": "session canceled"}, format="json"
    )
    assert voided.status_code == 200
    assert audit_rows(Action.INVOICE_VOIDED, invoice["id"]) == 1
    assert audit_rows(Action.INVOICE_CREATED, invoice["id"]) == 1


# --------------------------------------------------------------------------- #
# Billability rules
# --------------------------------------------------------------------------- #


def test_no_show_is_billable_canceled_is_not(owner, make_client, make_session):
    api, user = owner
    client = make_client()
    no_show = make_session(user, client, status=AppointmentStatus.NO_SHOW)
    canceled = make_session(user, client, status=AppointmentStatus.CANCELED)

    ids = [row["id"] for row in api.get(UNBILLED).json()]
    assert no_show.pk in ids  # bill or not: the owner's call (plan §7.1)
    assert canceled.pk not in ids

    invoice = make_invoice(api, client, [session_item(no_show)])
    assert invoice["total_minor"] == 150000

    refused = api.post(
        INVOICES,
        {"client_id": client.pk, "items": [session_item(canceled)]},
        format="json",
    )
    assert refused.status_code == 400


def test_double_billing_rejected_rebill_after_void_allowed(owner, make_client, make_session):
    api, user = owner
    client = make_client()
    session = make_session(user, client)

    make_invoice(api, client, [session_item(session)])
    clash = api.post(
        INVOICES,
        {"client_id": client.pk, "items": [session_item(session)]},
        format="json",
    )
    assert clash.status_code == 409  # already on an active invoice

    # voiding frees the session to be invoiced again (rows deactivated, not gone)
    first = api.get(INVOICES).json()[0]
    api.post(f"{INVOICES}{first['id']}/void/", {"reason": "mispriced"}, format="json")
    rebiiled = make_invoice(api, client, [session_item(session)])
    assert rebiiled["total_minor"] == 150000


def test_default_rate_not_applied_across_currencies(owner, make_client, make_session):
    api, user = owner
    client = make_client()  # default INR ₹1,500
    session = make_session(user, client)

    # a USD invoice cannot silently reuse the INR default rate
    refused = api.post(
        INVOICES,
        {"client_id": client.pk, "currency": "USD", "items": [session_item(session)]},
        format="json",
    )
    assert refused.status_code == 400

    explicit = make_invoice(
        api,
        client,
        [session_item(session, unit_price_minor=2000)],
        currency="USD",
    )
    assert explicit["currency"] == "USD"
    assert explicit["total_minor"] == 2000


# --------------------------------------------------------------------------- #
# Draft edits
# --------------------------------------------------------------------------- #


def test_draft_edit_replaces_items_and_recomputes(owner, make_client, make_session):
    api, user = owner
    client = make_client()
    session = make_session(user, client)
    invoice = make_invoice(api, client, [session_item(session)])

    resp = api.patch(
        f"{INVOICES}{invoice['id']}/",
        {
            "items": [
                session_item(session, unit_price_minor=120000),
                {"kind": "CUSTOM", "description": "Late fee", "unit_price_minor": 10000},
            ]
        },
        format="json",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_minor"] == 130000  # ₹1,200 session + ₹100 custom
    assert len(body["line_items"]) == 2

    # issued invoices are immutable
    api.post(f"{INVOICES}{invoice['id']}/issue/", {}, format="json")
    again = api.patch(
        f"{INVOICES}{invoice['id']}/", {"items": [session_item(session)]}, format="json"
    )
    assert again.status_code == 409


def test_package_line_bills_the_bundle(owner, make_client):
    api, user = owner
    client = make_client()
    invoice = make_invoice(
        api,
        client,
        [
            {
                "kind": "PACKAGE",
                "description": "10-session pack",
                "sessions_total": 10,
                "unit_price_minor": 150000,
            }
        ],
    )
    assert invoice["total_minor"] == 10 * 150000
    package = api.get("/api/billing/packages/").json()[0]
    assert package["sessions_total"] == 10
    assert package["sessions_used"] == 0  # redemptions land in a later phase
    assert package["sessions_remaining"] == 10


# --------------------------------------------------------------------------- #
# Role gates
# --------------------------------------------------------------------------- #


def test_role_gates(owner, billing_user, practitioner, frontdesk, make_client, make_session):
    api_owner, user = owner
    api_billing, _ = billing_user
    api_doc, doc = practitioner
    api_front, _ = frontdesk
    client = make_client()

    # practitioners and front desk have no billing actions at all (plan §3)
    assert api_doc.get(INVOICES).status_code == 403
    assert api_front.get(UNBILLED).status_code == 403
    assert (
        api_doc.post(
            INVOICES, {"client_id": client.pk, "items": [session_item(make_session(doc, client))]}
        ).status_code
        == 403
    )

    # the dedicated billing role has exactly its lane
    assert api_billing.get(INVOICES).status_code == 200
    made = api_billing.post(
        INVOICES,
        {"client_id": client.pk, "items": [session_item(make_session(user, client))]},
        format="json",
    )
    assert made.status_code == 201


# --------------------------------------------------------------------------- #
# PARTIAL/PAID derivation stub (real allocations arrive in Phase 6)
# --------------------------------------------------------------------------- #


def test_derive_status_stub():
    from billing.models import InvoiceStatus

    assert derive_status(100000, []) == InvoiceStatus.ISSUED
    assert derive_status(100000, [(100000, 0)]) == InvoiceStatus.PAID
    assert derive_status(100000, [(60000, 0)]) == InvoiceStatus.PARTIAL
    assert derive_status(100000, [(100000, 40000)]) == InvoiceStatus.PARTIAL  # refund re-opens
    assert derive_status(100000, [(60000, 0), (50000, 0)]) == InvoiceStatus.PAID  # overpay
    assert derive_status(0, []) == InvoiceStatus.PAID
