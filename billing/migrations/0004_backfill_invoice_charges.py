"""Backfill CHARGE ledger rows for invoices issued before Phase 6.

issue_invoice has written a CHARGE entry per issuance since Phase 6; this
one-off backfill creates the same rows for invoices already ISSUED in the
dev database so reconciliation ties from day one. Idempotent: skips any
invoice that already has a CHARGE entry.
"""

from django.db import migrations
from django.utils import timezone as dj_timezone


def backfill_charges(apps, schema_editor):
    Invoice = apps.get_model("billing", "Invoice")
    LedgerEntry = apps.get_model("billing", "LedgerEntry")
    for invoice in Invoice.objects.filter(status__in=["ISSUED", "PARTIAL", "PAID"]):
        if invoice.number and not LedgerEntry.objects.filter(
            invoice_id=invoice.pk, type="CHARGE"
        ).exists():
            LedgerEntry.objects.create(
                org_id=invoice.org_id,
                client_id=invoice.client_id,
                invoice_id=invoice.pk,
                entry_date=invoice.issue_date or dj_timezone.localdate(),
                type="CHARGE",
                amount_minor=invoice.total_minor,
                currency=invoice.currency,
                memo=f"Invoice #{invoice.number} (backfill)",
            )


def noop_reverse(apps, schema_editor):
    # Reversal deliberately leaves the rows: the 0003 triggers are still
    # active at this point (they drop only after 0004 reverses), and the
    # backfilled CHARGE rows are legitimate ledger history anyway.
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0003_ledger_append_only_triggers"),
    ]

    operations = [
        migrations.RunPython(backfill_charges, noop_reverse),
    ]
