"""Append-only enforcement, layer 2: Postgres triggers on audit_auditlog.

Django-level guards (AuditLog.save/delete refusing changes) stop application
code; these triggers stop EVERYTHING — raw SQL, other clients, even the
database owner. UPDATE, DELETE and TRUNCATE all raise; INSERT is the only
permitted write. This is the plan §3 gate: "audit_log is append-only at the
SQL level".
"""

from django.db import migrations

CREATE = """
CREATE OR REPLACE FUNCTION audit_log_block_modification() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: % is not permitted', TG_OP;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER audit_log_no_update
    BEFORE UPDATE ON audit_auditlog
    FOR EACH ROW EXECUTE FUNCTION audit_log_block_modification();

CREATE TRIGGER audit_log_no_delete
    BEFORE DELETE ON audit_auditlog
    FOR EACH ROW EXECUTE FUNCTION audit_log_block_modification();

CREATE TRIGGER audit_log_no_truncate
    BEFORE TRUNCATE ON audit_auditlog
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_block_modification();
"""

DROP = """
DROP TRIGGER IF EXISTS audit_log_no_update ON audit_auditlog;
DROP TRIGGER IF EXISTS audit_log_no_delete ON audit_auditlog;
DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_auditlog;
DROP FUNCTION IF EXISTS audit_log_block_modification();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(CREATE, DROP),
    ]
