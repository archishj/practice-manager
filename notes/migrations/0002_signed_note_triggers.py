"""Signed-note immutability, layer 2: Postgres triggers on notes_sessionnote.

Django-level guards (SessionNote.save/delete refusing signed-row writes) stop
application code; these triggers stop EVERYTHING — raw SQL, other clients,
even the database owner. The DRAFT → SIGNED transition itself passes (OLD is
still DRAFT); every later UPDATE on a signed row raises, and signed rows can
never be deleted. Corrections are addenda, never edits (plan §2/§4).
"""

from django.db import migrations

CREATE = """
CREATE OR REPLACE FUNCTION notes_block_signed_modification() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.status = 'SIGNED' THEN
        RAISE EXCEPTION 'signed session notes are immutable';
    END IF;
    IF TG_OP = 'DELETE' AND OLD.status = 'SIGNED' THEN
        RAISE EXCEPTION 'signed session notes cannot be deleted';
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER session_note_no_signed_update
    BEFORE UPDATE ON notes_sessionnote
    FOR EACH ROW EXECUTE FUNCTION notes_block_signed_modification();

CREATE TRIGGER session_note_no_signed_delete
    BEFORE DELETE ON notes_sessionnote
    FOR EACH ROW EXECUTE FUNCTION notes_block_signed_modification();
"""

DROP = """
DROP TRIGGER IF EXISTS session_note_no_signed_update ON notes_sessionnote;
DROP TRIGGER IF EXISTS session_note_no_signed_delete ON notes_sessionnote;
DROP FUNCTION IF EXISTS notes_block_signed_modification();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("notes", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(CREATE, DROP),
    ]
