"""Append-only audit log (plan §3).

Two enforcement layers:
1. Django: save()/delete() refuse updates on this model.
2. Postgres: triggers reject UPDATE / DELETE / TRUNCATE for ANY role —
   including the DB owner. Neither buggy code nor a careless admin can
   rewrite history; corrections are new rows, never edits.

Rows hold metadata ONLY — actor, action, entity ids, IP, user agent.
Never note bodies, never full PII payloads (plan §3: the log must be
safe by construction, because logs get backed up and shipped around).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from core.models import Organization


class Action(models.TextChoices):
    USER_LOGIN_SUCCESS = "USER_LOGIN_SUCCESS", "Login"
    USER_LOGIN_FAILED = "USER_LOGIN_FAILED", "Failed login"
    USER_LOGOUT = "USER_LOGOUT", "Logout"
    MFA_ENROLLED = "MFA_ENROLLED", "MFA device enrolled"
    MFA_VERIFIED = "MFA_VERIFIED", "MFA verified"
    MFA_VERIFY_FAILED = "MFA_VERIFY_FAILED", "MFA verification failed"
    CLIENT_CREATED = "CLIENT_CREATED", "Client created"
    CLIENT_UPDATED = "CLIENT_UPDATED", "Client updated"
    CLIENT_ARCHIVED = "CLIENT_ARCHIVED", "Client archived"
    CLIENT_UNARCHIVED = "CLIENT_UNARCHIVED", "Client unarchived"
    CLIENT_PROFILE_VIEWED = "CLIENT_PROFILE_VIEWED", "Client profile viewed"
    DOC_UPLOADED = "DOC_UPLOADED", "Document uploaded"
    DOC_VIEWED = "DOC_VIEWED", "Document viewed"
    APPOINTMENT_CREATED = "APPOINTMENT_CREATED", "Appointment created"
    APPOINTMENT_RESCHEDULED = "APPOINTMENT_RESCHEDULED", "Appointment rescheduled"
    APPOINTMENT_CONFIRMED = "APPOINTMENT_CONFIRMED", "Appointment confirmed"
    APPOINTMENT_COMPLETED = "APPOINTMENT_COMPLETED", "Appointment completed"
    APPOINTMENT_CANCELED = "APPOINTMENT_CANCELED", "Appointment canceled"
    APPOINTMENT_NO_SHOW = "APPOINTMENT_NO_SHOW", "No-show recorded"
    APPOINTMENT_REOPENED = "APPOINTMENT_REOPENED", "Appointment reopened"
    GOOGLE_CONNECTED = "GOOGLE_CONNECTED", "Google Calendar connected"
    GOOGLE_DISCONNECTED = "GOOGLE_DISCONNECTED", "Google Calendar disconnected"
    ROOM_ASSIGNED = "ROOM_ASSIGNED", "Room assigned"
    ROOM_UNASSIGNED = "ROOM_UNASSIGNED", "Room unassigned"
    SERIES_CREATED = "SERIES_CREATED", "Recurring series created"
    SERIES_FORKED = "SERIES_FORKED", "Series forked (this and following)"
    # Phase 4 — session notes (every content read and write is audited)
    NOTE_VIEWED = "NOTE_VIEWED", "Session note viewed"
    NOTE_BREAK_GLASS_VIEWED = "NOTE_BREAK_GLASS_VIEWED", "Session note viewed (break-glass)"
    NOTE_EDITED = "NOTE_EDITED", "Session note created or edited"
    NOTE_SIGNED = "NOTE_SIGNED", "Session note signed"
    # Phase 5 — invoicing (numbering and money changes are audited)
    INVOICE_CREATED = "INVOICE_CREATED", "Invoice created"
    INVOICE_UPDATED = "INVOICE_UPDATED", "Invoice draft edited"
    INVOICE_ISSUED = "INVOICE_ISSUED", "Invoice issued (number assigned)"
    INVOICE_VOIDED = "INVOICE_VOIDED", "Invoice voided"
    # Phase 6 — payments, statements, ledger
    STATEMENT_IMPORTED = "STATEMENT_IMPORTED", "Bank statement imported"
    STATEMENT_RELINKED = "STATEMENT_RELINKED", "Statement entry re-linked to a client"
    PAYMENT_RECORDED = "PAYMENT_RECORDED", "Payment recorded"
    PAYMENT_LINKED = "PAYMENT_LINKED", "Statement entry linked to a client"
    PAYMENT_IGNORED = "PAYMENT_IGNORED", "Statement entry marked ignore"
    PAYMENT_ALLOCATED = "PAYMENT_ALLOCATED", "Payment allocated to invoices"
    PAYMENT_REFUNDED = "PAYMENT_REFUNDED", "Payment refunded"
    # Later phases (added as they become real):
    # ROLE_CHANGED, ...


class AuditLog(models.Model):
    org = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=50, choices=Action.choices, db_index=True)
    entity_type = models.CharField(max_length=100, blank=True, default="")
    entity_id = models.CharField(max_length=64, blank=True, default="")
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["action", "created_at"])]

    def __str__(self) -> str:
        return f"{self.action} @ {self.created_at:%Y-%m-%d %H:%M}"

    # ---- append-only enforcement, layer 1 (layer 2 = DB triggers) --------- #

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("AuditLog is append-only: updates are not permitted.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):  # instance-level delete
        raise ValueError("AuditLog is append-only: deletes are not permitted.")
