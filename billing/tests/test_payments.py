"""Phase 6 money gates (plan §4):

- ₹3,000 entry splits across two ₹1,500 sessions/invoices
- USD payment against an INR invoice is refused
- SIGKILL mid-payment never leaves a payment without its ledger row
- reconciliation ties per currency (ledger == payments − refunds)
- refunds re-open balances; ledger is append-only at every layer
- advance payments are client credit with the ≈N-covered-sessions estimate
"""

from __future__ import annotations

from datetime import datetime

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone as dj_timezone

from audit.models import Action, AuditLog
from billing.models import (
    LedgerEntry,
    LedgerType,
    Payment,
    Refund,
)

INVOICES = "/api/billing/invoices/"
PAYMENTS = "/api/billing/payments/"
RECON = "/api/billing/reconciliation/"


def make_issued_invoice(api, client, amount_minor=150000, currency="INR"):
    created = api.post(
        INVOICES,
        {
            "client_id": client.pk,
            "currency": currency,
            "items": [
                {
                    "kind": "CUSTOM",
                    "description": "Session fee",
                    "unit_price_minor": amount_minor,
                }
            ],
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    issued = api.post(f"{INVOICES}{created.json()['id']}/issue/", {}, format="json")
    assert issued.status_code == 200, issued.json()
    return issued.json()


def record_payment(api, client, amount_minor, currency="INR", method="CASH"):
    resp = api.post(
        PAYMENTS,
        {
            "client_id": client.pk,
            "amount_minor": amount_minor,
            "currency": currency,
            "method": method,
            "received_at": "2026-12-10T11:00:00Z",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()


def test_three_thousand_splits_across_two_invoices(owner, make_client):
    api, user = owner
    client = make_client()
    invoice_a = make_issued_invoice(api, client)
    invoice_b = make_issued_invoice(api, client)

    payment = record_payment(api, client, 300000)

    resp = api.post(
        f"{PAYMENTS}{payment['id']}/allocate/",
        {
            "allocations": [
                {"invoice_id": invoice_a["id"], "amount_minor": 150000},
                {"invoice_id": invoice_b["id"], "amount_minor": 150000},
            ]
        },
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    body = resp.json()
    assert body["allocated_minor"] == 300000
    assert body["unallocated_minor"] == 0

    for invoice in (invoice_a, invoice_b):
        fresh = api.get(f"{INVOICES}{invoice['id']}/").json()
        assert fresh["balance_minor"] == 0
        assert fresh["payment_status"] == "PAID"


def test_usd_payment_against_inr_invoice_refused(owner, make_client):
    api, user = owner
    client = make_client()
    inr_invoice = make_issued_invoice(api, client)
    usd_payment = record_payment(api, client, 2000, currency="USD")

    refused = api.post(
        f"{PAYMENTS}{usd_payment['id']}/allocate/",
        {"allocations": [{"invoice_id": inr_invoice["id"], "amount_minor": 2000}]},
        format="json",
    )
    assert refused.status_code == 400
    assert "never mixed" in str(refused.json()["allocations"])


def test_partial_allocation_derives_partial(owner, make_client):
    api, user = owner
    client = make_client()
    invoice = make_issued_invoice(api, client)
    payment = record_payment(api, client, 100000)

    resp = api.post(
        f"{PAYMENTS}{payment['id']}/allocate/",
        {"allocations": [{"invoice_id": invoice["id"], "amount_minor": 100000}]},
        format="json",
    )
    assert resp.status_code == 200
    fresh = api.get(f"{INVOICES}{invoice['id']}/").json()
    assert fresh["payment_status"] == "PARTIAL"
    assert fresh["balance_minor"] == 50000

    # over-allocation is a conflict, never a silent negative balance
    extra = record_payment(api, client, 100000)
    clash = api.post(
        f"{PAYMENTS}{extra['id']}/allocate/",
        {"allocations": [{"invoice_id": invoice["id"], "amount_minor": 60000}]},
        format="json",
    )
    assert clash.status_code == 409


def test_refund_reopens_the_invoice(owner, make_client):
    api, user = owner
    client = make_client()
    invoice = make_issued_invoice(api, client)
    payment = record_payment(api, client, 150000)
    allocation = api.post(
        f"{PAYMENTS}{payment['id']}/allocate/",
        {"allocations": [{"invoice_id": invoice["id"], "amount_minor": 150000}]},
        format="json",
    ).json()["allocations"][0]

    fresh = api.get(f"{INVOICES}{invoice['id']}/").json()
    assert fresh["payment_status"] == "PAID"

    refunded = api.post(
        f"{PAYMENTS}{payment['id']}/refund/",
        {
            "amount_minor": 50000,
            "reason": "Goodwill adjustment",
            "allocation_id": allocation["id"],
        },
        format="json",
    )
    assert refunded.status_code == 200
    fresh = api.get(f"{INVOICES}{invoice['id']}/").json()
    assert fresh["balance_minor"] == 50000  # the refund re-opened it
    assert fresh["payment_status"] == "PARTIAL"

    # a fully refunded invoice can be voided (net applied == 0)
    api.post(
        f"{PAYMENTS}{payment['id']}/refund/",
        {"amount_minor": 100000, "reason": "full reversal", "allocation_id": allocation["id"]},
        format="json",
    )
    voided = api.post(
        f"{INVOICES}{invoice['id']}/void/", {"reason": "never collected"}, format="json"
    )
    assert voided.status_code == 200
    # ... but a paid-but-unrefunded invoice cannot silently vanish
    other = make_issued_invoice(api, client)
    api.post(f"{INVOICES}{other['id']}/void/", {"reason": "x"}, format="json")  # no payments: ok


def test_void_issued_with_applied_money_refused(owner, make_client):
    api, user = owner
    client = make_client()
    invoice = make_issued_invoice(api, client)
    payment = record_payment(api, client, 150000)
    api.post(
        f"{PAYMENTS}{payment['id']}/allocate/",
        {"allocations": [{"invoice_id": invoice["id"], "amount_minor": 150000}]},
        format="json",
    )
    refused = api.post(
        f"{INVOICES}{invoice['id']}/void/", {"reason": "try"}, format="json"
    )
    assert refused.status_code == 409


def test_payment_never_exists_without_ledger(owner, make_client, monkeypatch):
    """The SIGKILL gate: anything failing between payment and ledger write
    rolls the whole thing back — no orphan payments, ever."""
    api, user = owner
    client = make_client()

    def boom(*args, **kwargs):
        raise RuntimeError("crash between payment and ledger")

    monkeypatch.setattr(LedgerEntry.objects, "create", boom)
    with pytest.raises(RuntimeError):
        from billing.payments import record_payment as record

        record(
            user=user,
            org=client.org,
            client=client,
            amount_minor=50000,
            currency="INR",
            method="CASH",
            received_at=dj_timezone.make_aware(datetime(2026, 12, 10, 11, 0)),
        )
    assert Payment.objects.count() == 0
    assert LedgerEntry.objects.count() == 0


def test_ledger_is_append_only(owner, make_client):
    api, user = owner
    client = make_client()
    record_payment(api, client, 50000)

    # layer 1: Django guards
    row = LedgerEntry.objects.get()
    row.amount_minor = 0
    with pytest.raises(ValueError):
        row.save()
    with pytest.raises(ValueError):
        row.delete()

    # layer 2: Postgres triggers refuse raw SQL for ANY client
    with pytest.raises(DatabaseError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE billing_ledgerentry SET amount_minor = 0 WHERE id = %s",
                    [row.pk],
                )


def test_reconciliation_ties_per_currency(owner, make_client):
    api, user = owner
    inr_client = make_client(first_name="Indira", last_name="Rupee")
    usd_client = make_client(first_name="Uma", last_name="Dollar")
    record_payment(api, inr_client, 150000)
    record_payment(api, inr_client, 50000)
    record_payment(api, usd_client, 2000, currency="USD")

    from billing.payments import refund_payment

    payment = Payment.objects.filter(client=inr_client).first()
    other = Payment.objects.filter(client=inr_client).exclude(pk=payment.pk).first()
    refund_payment(
        user=user, payment=payment, amount_minor=25000, reason="partial return"
    )
    refund_payment(
        user=user, payment=other, amount_minor=10000, reason="goodwill"
    )

    report = api.get(RECON).json()
    inr = report["currencies"]["INR"]
    usd = report["currencies"]["USD"]
    assert inr["ties"] is True
    assert usd["ties"] is True
    assert inr["payments_minor"] == 200000
    assert inr["refunds_minor"] == 35000

    # a rogue refund written without the service (no ledger row) is exactly
    # the drift reconciliation exists to catch
    Refund.objects.create(
        payment=other, amount_minor=5000, reason="unledgered", recorded_by=user
    )
    drifted = api.get(RECON).json()["currencies"]["INR"]
    assert drifted["ties"] is False


def test_advance_payment_is_credit_with_session_estimate(owner, make_client):
    api, user = owner
    client = make_client()  # default rate: ₹1,500
    record_payment(api, client, 450000)  # no allocation → credit

    ledger = api.get(f"/api/billing/ledger/?client_id={client.pk}").json()
    summary = ledger["summary"]
    assert summary["credit_minor"] == 450000
    assert summary["covered_sessions"] == 3  # ≈ 3 paid sessions at the rate
    assert ledger["closing_balances"]["INR"] == -450000

    payments = api.get(f"{PAYMENTS}?client_id={client.pk}").json()
    assert len(payments) == 1
    assert payments[0]["unallocated_minor"] == 450000


def test_issue_writes_charge_and_void_reverses_it(owner, make_client):
    api, user = owner
    client = make_client()
    invoice = make_issued_invoice(api, client)

    charge = LedgerEntry.objects.get(invoice_id=invoice["id"], type=LedgerType.CHARGE)
    assert charge.amount_minor == 150000

    # issue → charge on the ledger; void before any money → ADJUSTMENT reversal
    voided = api.post(
        f"{INVOICES}{invoice['id']}/void/", {"reason": "client left"}, format="json"
    )
    assert voided.status_code == 200
    entries = list(
        LedgerEntry.objects.filter(invoice_id=invoice["id"]).values_list("type", "amount_minor")
    )
    assert entries == [("CHARGE", 150000), ("ADJUSTMENT", -150000)]


def test_client_payment_index_and_roles(
    owner, billing_user, practitioner, frontdesk, make_client
):
    api_owner, user = owner
    api_billing, _ = billing_user
    api_doc, _ = practitioner
    api_front, _ = frontdesk
    client = make_client()
    record_payment(api_owner, client, 120000)

    # the per-client index the Billing tab shows
    only = api_owner.get(f"{PAYMENTS}?client_id={client.pk}").json()
    assert len(only) == 1 and only[0]["client_id"] == client.pk

    # the billing role shares the lane; practitioners/front desk do not
    assert api_billing.get(PAYMENTS).status_code == 200
    assert api_doc.get(PAYMENTS).status_code == 403
    assert api_front.get(RECON).status_code == 403
    assert api_doc.post(
        "/api/billing/statements/", {}, format="multipart"
    ).status_code == 403


def test_manual_payment_audited(owner, make_client):
    api, user = owner
    client = make_client()
    record_payment(api, client, 50000)
    payment = Payment.objects.get()
    assert AuditLog.objects.filter(
        action=Action.PAYMENT_RECORDED, entity_id=str(payment.pk)
    ).exists()
