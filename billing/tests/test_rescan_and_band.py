"""The rescan / amount-band / reference-guard feature set (user-requested):

- rescan button: re-runs exact-VPA matching over open entries, so UPI ids
  added to a client AFTER an import still pick their entries up
- exact matches override suggestions; ignored entries stay ignored
- the Settings amount band imports out-of-range credits as ignored
- a reference already recorded on a payment (manual first, statement later)
  never double-counts — auto paths skip, manual repeats get a 409
- one VPA belongs to one client (registration guard, clients app)
"""

from __future__ import annotations

from billing.models import LedgerEntry, LedgerType, StatementEntry
from billing.tests.test_statements import statement_file, upi_row

STATEMENTS = "/api/billing/statements/"
RESCAN = "/api/billing/statements/rescan/"
IMPORT_SETTINGS = "/api/billing/import-settings/"
PAYMENTS = "/api/billing/payments/"


def register_upi(api, client, value):
    """Re-save the client with the VPA attached (full-list replace)."""
    payload = {
        "first_name": client.first_name,
        "last_name": client.last_name,
        "upi_ids": [{"value": value, "label": "Primary"}],
    }
    resp = api.patch(f"/api/clients/{client.pk}/", payload, format="json")
    assert resp.status_code == 200, resp.json()
    return resp.json()


def test_rescan_links_newly_registered_upi(owner, make_client, db):
    api, user = owner
    payee = make_client(first_name="Rohit", last_name="Menon")

    resp = api.post(
        STATEMENTS,
        {"file": statement_file(
            [upi_row("3217689422", "MYSTERY PAYER", "rohit.m@okicici", "1500.00")]
        )},
        format="multipart",
    )
    assert resp.json()["summary"]["unmatched"] == 1  # nothing registered yet

    register_upi(api, payee, "rohit.m@okicici")

    summary = api.post(RESCAN, {}, format="json").json()
    assert summary["checked"] == 1
    assert summary["auto_linked"] == 1
    assert summary["linked_to"] == [{"client": "Rohit Menon", "count": 1}]
    assert summary["still_open"] == 0

    entry = StatementEntry.objects.get()
    assert entry.match_status == "MATCHED"
    assert entry.payment.client == payee
    assert LedgerEntry.objects.filter(
        client=payee, type=LedgerType.PAYMENT, amount_minor=-150000
    ).exists()

    # a second press is a clean no-op
    idle = api.post(RESCAN, {}, format="json").json()
    assert idle["checked"] == 0 and idle["auto_linked"] == 0


def test_rescan_exact_match_overrides_suggestion_but_ignored_stays(owner, make_client, db):
    api, user = owner
    client = make_client(first_name="Sharad", last_name="Deshpande")

    # an unmasked VPA in the narration, but not registered at import time —
    # the name alone produces a suggestion
    resp = api.post(
        STATEMENTS,
        {"file": statement_file(
            [upi_row("555000111222", "SHARAD DESHPANDE", "sharad@okaxis", "1200.00")]
        )},
        format="multipart",
    )
    assert resp.json()["summary"]["suggested"] == 1

    # an unrelated entry the user explicitly ignored
    api.post(
        STATEMENTS,
        {"file": statement_file(
            [upi_row("777000222333", "MYSTERY SHOPPER", "mystery@ybl", "300.00")],
            name="second.xlsx",
        )},
        format="multipart",
    )
    ignored_entry = StatementEntry.objects.get(upi_reference_no="777000222333")
    api.post(
        f"/api/billing/statements/entries/{ignored_entry.pk}/ignore/", {}, format="json"
    )

    register_upi(api, client, "sharad@okaxis")

    summary = api.post(RESCAN, {}, format="json").json()
    assert summary["auto_linked"] == 1

    suggested = StatementEntry.objects.get(upi_reference_no="555000111222")
    assert suggested.match_status == "MATCHED"  # exact beat the old suggestion

    # the ignored entry was never even considered — the decision is final
    ignored_entry.refresh_from_db()
    assert ignored_entry.match_status == "IGNORED"
    assert ignored_entry.payment is None


def test_amount_band_imports_out_of_range_as_ignored(owner, make_client, db):
    api, user = owner
    band = api.post(
        IMPORT_SETTINGS, {"min_amount": "500.00", "max_amount": "5000.00"}, format="json"
    )
    assert band.status_code == 200
    assert band.json() == {"min_amount": "500.00", "max_amount": "5000.00"}

    resp = api.post(
        STATEMENTS,
        {"file": statement_file(
            [
                upi_row("111000111111", "SMALL ACH", "small@ybl", "75.00"),
                upi_row("222000222222", "SESSION FEE", "session@ybl", "1500.00"),
                upi_row("333000333333", "BIG TRANSFER", "big@ybl", "157646.00"),
            ]
        )},
        format="multipart",
    )
    summary = resp.json()["summary"]
    assert summary["imported"] == 3
    assert summary["outside_band"] == 2
    assert summary["unmatched"] == 1

    queue = api.get("/api/billing/statements/entries/").json()
    assert len(queue) == 1  # only the in-band credit needs a decision
    assert queue[0]["upi_reference_no"] == "222000222222"

    # out-of-band rows are still on the record — nothing silently vanished
    ignored = api.get("/api/billing/statements/entries/?status=IGNORED").json()
    assert {row["upi_reference_no"] for row in ignored} == {
        "111000111111",
        "333000333333",
    }


def test_band_validation_and_clearing(owner, db):
    api, user = owner
    api.post(IMPORT_SETTINGS, {"min_amount": "500.00", "max_amount": "100.00"}, format="json")
    assert (
        api.post(
            IMPORT_SETTINGS, {"min_amount": "500.00", "max_amount": "100.00"}, format="json"
        ).status_code
        == 400
    )
    assert api.post(IMPORT_SETTINGS, {"min_amount": "abc"}, format="json").status_code == 400

    cleared = api.post(IMPORT_SETTINGS, {"min_amount": "", "max_amount": ""}, format="json")
    assert cleared.json() == {"min_amount": None, "max_amount": None}


def test_reference_conflict_manual_payment_first(owner, make_client, db):
    """Manual entry recorded with the bank ref, statement arrives later: the
    auto path refuses to double-count; a human decides in the queue."""
    api, user = owner
    payee = make_client(first_name="Rohit", last_name="Menon")
    from clients.models import ClientUpiId

    ClientUpiId.objects.create(client=payee, value="rohit.m@okicici", label="Primary")

    manual = api.post(
        PAYMENTS,
        {
            "client_id": payee.pk,
            "amount_minor": 150000,
            "currency": "INR",
            "method": "UPI",
            "received_at": "2026-12-01T11:00:00Z",
            "reference_no": "3217689422",
        },
        format="json",
    )
    assert manual.status_code == 201

    resp = api.post(
        STATEMENTS,
        {"file": statement_file([upi_row("3217689422", "R MENON", "rohit.m@okicici", "1500.00")])},
        format="multipart",
    )
    summary = resp.json()["summary"]
    assert summary["auto_matched"] == 0
    assert summary["reference_conflicts"] == 1
    assert summary["unmatched"] == 1

    from billing.models import Payment

    assert Payment.objects.count() == 1  # the manual one only — no double-count
    entry = StatementEntry.objects.get()
    assert entry.match_status == "UNMATCHED"

    # the rescan agrees: not auto-linkable until a human resolves it
    rescan = api.post(RESCAN, {}, format="json").json()
    assert rescan["auto_linked"] == 0
    assert rescan["reference_conflicts"] == 1


def test_duplicate_manual_reference_is_refused(owner, make_client, db):
    api, user = owner
    client = make_client()
    body = {
        "client_id": client.pk,
        "amount_minor": 50000,
        "currency": "INR",
        "method": "CASH",
        "received_at": "2026-12-02T11:00:00Z",
        "reference_no": "REF-9",
    }
    assert api.post(PAYMENTS, body, format="json").status_code == 201
    assert api.post(PAYMENTS, body, format="json").status_code == 409

    # blank references never collide (cash without a reference is normal)
    body["reference_no"] = ""
    assert api.post(PAYMENTS, body, format="json").status_code == 201


def test_relink_with_allocations_is_refused(owner, make_client, db):
    """A payment already applied to an invoice can't silently re-link — the
    allocations would cascade away and re-open balances."""
    api, user = owner
    client_a = make_client(first_name="Alpha", last_name="One")
    client_b = make_client(first_name="Beta", last_name="Two")
    from clients.models import ClientUpiId

    ClientUpiId.objects.create(client=client_a, value="alpha@okicici")

    api.post(
        STATEMENTS,
        {"file": statement_file([upi_row("111222333444", "ALPHA ONE", "alpha@okicici", "900.00")])},
        format="multipart",
    )
    entry = StatementEntry.objects.get()

    # issue an invoice and allocate the payment to it
    created = api.post(
        "/api/billing/invoices/",
        {
            "client_id": client_a.pk,
            "items": [{"kind": "CUSTOM", "description": "Session fee", "unit_price_minor": 90000}],
        },
        format="json",
    )
    issued = api.post(
        f"/api/billing/invoices/{created.json()['id']}/issue/", {}, format="json"
    )
    payment_id = entry.payment_id
    allocated = api.post(
        f"{PAYMENTS}{payment_id}/allocate/",
        {"allocations": [{"invoice_id": issued.json()["id"], "amount_minor": 90000}]},
        format="json",
    )
    assert allocated.status_code == 200

    moved = api.post(
        f"/api/billing/statements/entries/{entry.pk}/link/",
        {"client_id": client_b.pk},
        format="json",
    )
    assert moved.status_code == 409
    assert "allocations" in moved.json()["detail"]


def test_one_vpa_belongs_to_one_client(owner, make_client, db):
    api, user = owner
    client_a = make_client(first_name="Alpha", last_name="One")
    client_b = make_client(first_name="Beta", last_name="Two")

    register_upi(api, client_a, "alpha@okicici")

    # another client cannot claim the same VPA
    clash = api.patch(
        f"/api/clients/{client_b.pk}/",
        {
            "first_name": client_b.first_name,
            "upi_ids": [{"value": "alpha@okicici", "label": "Stolen"}],
        },
        format="json",
    )
    assert clash.status_code == 400
    assert "already registered to another client" in str(clash.json())

    # the same client re-saving their own id is fine (full-list replace)
    again = register_upi(api, client_a, "alpha@okicici")
    assert [u["value"] for u in again["upi_ids"]] == ["alpha@okicici"]
