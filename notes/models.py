"""Session notes (plan §4 Phase 4): one note per appointment, encrypted at rest.

Enforcement model:
- content: envelope-encrypted through the KeyProvider seam — the row holds
  ciphertext plus an opaque key reference; a raw DB dump alone reveals nothing
  clinical (plan §3 encryption table).
- DRAFT → SIGNED state machine: drafts are editable by their author with an
  optimistic `version`; signing is a one-way transition, after which the note
  is immutable and corrections are NoteAddendum rows (plan §2).
- layer 1 (Django): save()/delete() refuse to touch a signed row, however the
  code got there.
- layer 2 (Postgres): triggers reject UPDATE/DELETE on signed rows for ANY
  client, raw SQL included (migration 0002 — belt and braces, same pattern as
  the audit log).

Template support: `template` says how the UI renders the opaque content blob
(SOAP sections vs free-form text); the backend never parses clinical content.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from clients.models import Client
from core.crypto_fields import decrypt_value, encrypt_value
from core.models import Organization


class NoteStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    SIGNED = "SIGNED", "Signed (immutable)"


class NoteTemplate(models.TextChoices):
    SOAP = "SOAP", "SOAP (structured)"
    FREEFORM = "FREEFORM", "Free-form"


class SessionNote(models.Model):
    org = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="session_notes"
    )
    # 1:1 — the appointment is the central fact; a note belongs to exactly it
    appointment = models.OneToOneField(
        "scheduling.Appointment", on_delete=models.PROTECT, related_name="note"
    )
    # denormalized from the appointment so client-scoped queries never join
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="session_notes")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="authored_notes"
    )
    status = models.CharField(
        max_length=10, choices=NoteStatus.choices, default=NoteStatus.DRAFT, db_index=True
    )
    template = models.CharField(
        max_length=10, choices=NoteTemplate.choices, default=NoteTemplate.SOAP
    )
    # nonce(12) + AES-GCM ciphertext, keyed by the data key content_key_ref
    content_ct = models.BinaryField()
    content_key_ref = models.CharField(max_length=128)
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="signed_notes",
    )
    version = models.PositiveIntegerField(default=0)  # optimistic lock on drafts
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["org", "client"])]

    def __str__(self) -> str:
        return f"Note #{self.pk} — {self.client} ({self.get_status_display()})"

    # ---- immutability, layer 1 (layer 2 = Postgres triggers, migration 0002) - #

    def save(self, *args, **kwargs):
        if getattr(self, "_loaded_status", None) == NoteStatus.SIGNED:
            raise ValueError("Signed notes are immutable — add an addendum instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == NoteStatus.SIGNED:
            raise ValueError("Signed notes cannot be deleted.")

    @classmethod
    def from_db(cls, db, field_names, values):
        """Remember the loaded status so save() can refuse signed-row writes."""
        instance = super().from_db(db, field_names, values)
        instance._loaded_status = instance.status
        return instance

    # ---- content encryption (one data key per note, many revisions) -------- #

    def set_content(self, text: str) -> None:
        """Encrypt content; the data key is minted once and reused on edits."""
        if self.content_key_ref:
            self.content_ct, self.content_key_ref = encrypt_value(
                text, key_ref=self.content_key_ref
            )
        else:
            self.content_ct, self.content_key_ref = encrypt_value(text)

    @property
    def content(self) -> str:
        return decrypt_value(bytes(self.content_ct), self.content_key_ref)


class NoteAddendum(models.Model):
    """Correction appended beneath a signed note — the note itself never moves."""

    note = models.ForeignKey(SessionNote, on_delete=models.CASCADE, related_name="addenda")
    # reuses the note's data key (one key per note, many values — plan §3)
    content_ct = models.BinaryField()
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="note_addenda"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"Addendum #{self.pk} on note #{self.note_id}"

    def set_content(self, text: str, key_ref: str) -> None:
        self.content_ct, _ = encrypt_value(text, key_ref=key_ref)

    @property
    def content(self) -> str:
        return decrypt_value(bytes(self.content_ct), self.note.content_key_ref)
