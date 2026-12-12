"""Phase 6 statement gates (plan §4): general parsing, metadata above the
table, dedupe, the never-blind-auto-link matcher, review queue decisions,
and re-link corrections.

Fixtures are synthetic .xlsx workbooks shaped like the real Indian-bank
export (decorative banner rows, account metadata above the header, separate
Deposit/Withdrawal columns, dd/mm/yy dates) — no real bank data lives here.
"""

from __future__ import annotations

import io

from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

HEADER_ROW = ["Date", "Narration", "Chq./Ref.No.", "Value Dt",
              "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"]


def build_xlsx(data_rows, metadata=("DEMO BANK LTD", "Account No: 00012345678",
                                    "Statement Period: 01/11/2026 to 30/11/2026")):
    """HDFC-style sheet: metadata lines + banner, header, data rows."""
    wb = Workbook()
    ws = wb.active
    for line in metadata:
        ws.append([line])
    ws.append(["*" * 40])
    ws.append(HEADER_ROW)
    ws.append(["*" * 10] * 7)
    for row in data_rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def statement_file(rows, name="statement.xlsx"):
    return SimpleUploadedFile(name, build_xlsx(rows), content_type="application/octet-stream")


def upi_row(ref, payer, upa, amount, date="04/11/26"):
    return [date, f"UPI-{payer}-{upa}-payment", ref, date, "", str(amount), "99000.00"]


def test_parser_units(db):
    from billing.statement_parser import (
        extract_masked_upi_hint,
        extract_payer_name,
        extract_upi_id,
        parse_amount,
        parse_date_cell,
    )

    assert parse_amount("₹ 1,500.00") == 150000
    assert parse_amount("1500/-") == 150000
    assert parse_amount("1,500.00 Cr") == 150000
    assert parse_amount("") is None
    assert parse_date_cell("04/11/26").isoformat() == "2026-11-04"  # dd/mm/yy
    assert parse_date_cell("2026-11-04").isoformat() == "2026-11-04"
    # unmasked VPA survives; front-masked never does
    assert extract_upi_id("UPI-R MENON-rohit.m@okicici-Thank you") == "rohit.m@okicici"
    assert extract_upi_id("UPI-R MENON-**********MEN@OKH-Truncated") == ""
    assert extract_masked_upi_hint("UPI-R MENON-**********MEN@OKH") == "men@okh"
    assert extract_payer_name("UPI-R MENON-rohit.m@okicici-Thank you") == "R MENON"
    assert extract_payer_name("UPI-SHEREYAR DARA VAKIL-**********EYAR@OKH") == (
        "SHEREYAR DARA VAKIL"
    )
    # ACH rows carry no VPA → they can never auto-match; whatever name
    # heuristic noise they produce just waits harmlessly in the review queue
    assert extract_upi_id("ACH D- ZERODHA BROKING LTD-UAPK6EKJWZOC5") == ""
    assert extract_payer_name("ACH D- ZERODHA BROKING LTD-UAPK6EKJWZOC5") == (
        "ZERODHA BROKING LTD"
    )
    assert extract_payer_name("UPI-ACH D-XYZ99") == ""  # no real word anywhere


def test_import_matches_and_reviews(owner, make_client, db):
    api, user = owner
    payee = make_client(first_name="Rohit", last_name="Menon")
    from clients.models import ClientUpiId

    ClientUpiId.objects.create(client=payee, value="rohit.m@okicici", label="Primary")
    # the client whose name the fuzzy matcher should suggest (never auto-link)
    make_client(first_name="Sharad", last_name="Deshpande")

    payload = statement_file(
        [
            # exact VPA → auto-matched (the one automatic path)
            ["01/11/26", "UPI-R MENON-rohit.m@okicici-payment",
             "3217689422", "01/11/26", "", "1500.00", "99000.00"],
            # name close to a client → suggestion, never auto
            ["02/11/26", "UPI-SHARAD DESHPAND-***MASKED@OKH-payment",
             "3217689423", "02/11/26", "", "1200.00", "100200.00"],
            # neither → review queue
            ["03/11/26", "UPI-UNKNOWN PERSON-abc@ybl-payment",
             "3217689424", "03/11/26", "", "700.00", "100900.00"],
            # money out → skipped
            ["03/11/26", "UPI-SWIGGY-swiggy@icici-food",
             "3217689425", "03/11/26", "400.00", "", "100500.00"],
        ]
    )

    resp = api.post("/api/billing/statements/", {"file": payload}, format="multipart")
    assert resp.status_code == 201, resp.json()
    summary = resp.json()["summary"]
    assert summary["imported"] == 3
    assert summary["auto_matched"] == 1
    assert summary["suggested"] == 1
    assert summary["unmatched"] == 1
    assert summary["skipped_debit"] == 1

    # metadata above the table is preserved, not mistaken for data
    assert any("DEMO BANK" in line for line in resp.json()["statement"]["metadata_lines"])

    # the auto-match created a payment + PAYMENT ledger row for the client
    from billing.models import LedgerEntry, LedgerType, Payment

    payment = Payment.objects.get()
    assert payment.client == payee and payment.amount_minor == 150000
    assert payment.statement_entry.parsed_upi_id == "rohit.m@okicici"
    assert LedgerEntry.objects.filter(
        client=payee, type=LedgerType.PAYMENT, amount_minor=-150000
    ).exists()

    queue = api.get("/api/billing/statements/entries/").json()
    assert len(queue) == 2  # suggested + unmatched await a decision
    suggested = next(row for row in queue if row["suggested_client_name"])
    assert suggested["suggested_client_name"] == "Sharad Deshpande"
    assert suggested["linked_client_name"] is None  # no payment before the OK


def test_reupload_is_idempotent_and_overlaps_dedupe(owner, make_client, db):
    api, user = owner
    rows = [upi_row("3217689422", "R MENON", "rohit.m@okicici", "1500.00")]
    first = api.post("/api/billing/statements/", {"file": statement_file(rows)}, format="multipart")
    assert first.status_code == 201

    same = api.post(
        "/api/billing/statements/", {"file": statement_file(rows)}, format="multipart"
    )
    assert same.status_code == 201
    assert same.json()["summary"]["already_imported"] is True

    # a different file with an overlapping reference: skipped as duplicate
    overlap = api.post(
        "/api/billing/statements/",
        {"file": statement_file(
            [upi_row("3217689422", "R MENON", "rohit.m@okicici", "1500.00"),
             upi_row("555000111222", "OTHER", "zz@ybl", "500.00", date="05/11/26")],
            name="overlap.xlsx")},
        format="multipart",
    )
    summary = overlap.json()["summary"]
    assert summary["imported"] == 1
    assert summary["duplicates"] == 1


def test_link_suggestion_creates_payment_and_audits(owner, make_client, db):
    api, user = owner
    payee = make_client(first_name="Sharad", last_name="Deshpande")
    resp = api.post(
        "/api/billing/statements/",
        {
            "file": statement_file(
                [upi_row("444555666777", "SHARAD DESHPANDE", "***M@OKH", "1200.00")]
            )
        },
        format="multipart",
    )
    assert resp.status_code == 201

    from billing.models import StatementEntry

    entry = StatementEntry.objects.get()
    assert entry.match_status == "SUGGESTED"
    assert entry.payment is None  # no payment before the OK

    linked = api.post(
        f"/api/billing/statements/entries/{entry.pk}/link/", {"client_id": payee.pk}, format="json"
    )
    assert linked.status_code == 201
    entry.refresh_from_db()
    assert entry.match_status == "MATCHED"
    assert entry.payment.client == payee
    assert entry.payment.amount_minor == 120000

    from audit.models import Action, AuditLog

    assert AuditLog.objects.filter(action=Action.PAYMENT_LINKED, entity_id=str(entry.pk)).exists()


def test_relink_writes_adjustments_never_edits(owner, make_client, db):
    api, user = owner
    payee_a = make_client(first_name="Alpha", last_name="One")
    payee_b = make_client(first_name="Beta", last_name="Two")
    from clients.models import ClientUpiId

    ClientUpiId.objects.create(client=payee_a, value="alpha@okicici")
    resp = api.post(
        "/api/billing/statements/",
        {"file": statement_file([upi_row("111222333444", "ALPHA ONE", "alpha@okicici", "900.00")])},
        format="multipart",
    )
    assert resp.json()["summary"]["auto_matched"] == 1

    from billing.models import LedgerEntry, LedgerType, StatementEntry

    entry = StatementEntry.objects.get()

    moved = api.post(
        f"/api/billing/statements/entries/{entry.pk}/link/",
        {"client_id": payee_b.pk},
        format="json",
    )
    assert moved.status_code == 200
    entry.refresh_from_db()
    assert entry.payment.client == payee_b

    # corrections are new rows: PAYMENT under A, ADJUSTMENT undoing it under A
    types_a = set(LedgerEntry.objects.filter(client=payee_a).values_list("type", flat=True))
    assert LedgerType.PAYMENT in types_a and LedgerType.ADJUSTMENT in types_a
    net_a = sum(LedgerEntry.objects.filter(client=payee_a).values_list("amount_minor", flat=True))
    assert net_a == 0  # A's ledger nets out; B carries the payment

    from audit.models import Action, AuditLog

    assert AuditLog.objects.filter(
        action=Action.STATEMENT_RELINKED, entity_id=str(entry.pk)
    ).exists()


def test_ignore_leaves_review_queue(owner, make_client, db):
    api, user = owner
    resp = api.post(
        "/api/billing/statements/",
        {"file": statement_file([upi_row("987654321000", "MYSTERY SHOPPER", "zz@ybl", "250.00")])},
        format="multipart",
    )
    assert resp.status_code == 201

    from billing.models import StatementEntry

    entry = StatementEntry.objects.get()
    ignored = api.post(f"/api/billing/statements/entries/{entry.pk}/ignore/", {}, format="json")
    assert ignored.status_code == 200
    entry.refresh_from_db()
    assert entry.match_status == "IGNORED"
    assert api.get("/api/billing/statements/entries/").json() == []
    # ignored entries are still inspectable
    assert api.get("/api/billing/statements/entries/?status=IGNORED").json() != []
