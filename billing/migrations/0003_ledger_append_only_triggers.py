"""Ledger append-only enforcement, layer 2: Postgres triggers.

Django-level guards (LedgerEntry.save/delete refusing changes) stop
application code; these triggers stop EVERYTHING — raw SQL, other clients,
even the database owner. UPDATE and DELETE raise; INSERT is the only
permitted write. Same pattern as audit_auditlog (plan §3).
"""

from django.db import migrations

CREATE = """
CREATE OR REPLACE FUNCTION ledger_block_modification() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'ledger entries are append-only: % is not permitted', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER ledger_entry_no_update
    BEFORE UPDATE ON billing_ledgerentry
    FOR EACH ROW EXECUTE FUNCTION ledger_block_modification();

CREATE TRIGGER ledger_entry_no_delete
    BEFORE DELETE ON billing_ledgerentry
    FOR EACH ROW EXECUTE FUNCTION ledger_block_modification();
"""

DROP = """
DROP TRIGGER IF EXISTS ledger_entry_no_update ON billing_ledgerentry;
DROP TRIGGER IF EXISTS ledger_entry_no_delete ON billing_ledgerentry;
DROP FUNCTION IF EXISTS ledger_block_modification();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("billing", "0002_bankstatement_ledgerentry_payment_allocation_refund_and_more"),
    ]

    operations = [
        migrations.RunSQL(CREATE, DROP),
    ]
