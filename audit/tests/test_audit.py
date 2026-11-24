"""Audit trail (plan §3 gate: 'audit_log is append-only at the SQL level')."""

from __future__ import annotations

import pytest
from django.db import connection, transaction
from django.db.utils import DatabaseError

from audit.models import Action, AuditLog
from audit.services import audit


@pytest.mark.django_db
def test_audit_write_captures_metadata():
    entry = audit(
        Action.USER_LOGIN_FAILED,
        entity_type="user",
        entity_id="someone",
    )
    assert entry.pk is not None
    assert entry.action == Action.USER_LOGIN_FAILED
    assert entry.entity_id == "someone"


@pytest.mark.django_db
def test_append_only_at_django_level():
    entry = audit(Action.USER_LOGOUT, entity_type="user", entity_id="someone")

    entry.action = Action.MFA_VERIFIED
    with pytest.raises(ValueError):
        entry.save()  # update refused

    with pytest.raises(ValueError):
        entry.delete()  # delete refused


@pytest.mark.django_db
def test_append_only_at_db_level():
    entry = audit(Action.USER_LOGOUT, entity_type="user", entity_id="someone")

    def expect_blocked(fn) -> None:
        # Run each attempt inside its own savepoint: a rejected statement
        # aborts the surrounding transaction in Postgres, and exiting the
        # atomic block rolls back cleanly so later statements still run.
        with pytest.raises(DatabaseError):
            with transaction.atomic():
                fn()

    # queryset-level writes go straight to SQL — the triggers reject them
    expect_blocked(lambda: AuditLog.objects.update(action=Action.MFA_VERIFIED))
    expect_blocked(lambda: AuditLog.objects.all().delete())

    # and so does raw SQL, as any role, including the table owner
    with connection.cursor() as cursor:
        expect_blocked(lambda: cursor.execute("UPDATE audit_auditlog SET action = 'HACKED'"))

    # reads and INSERTs still work — that's the whole point
    assert AuditLog.objects.filter(pk=entry.pk).exists()
    audit(Action.USER_LOGOUT, entity_type="user", entity_id="second-entry")
    assert AuditLog.objects.count() >= 2
