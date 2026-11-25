"""Clients: the people the practice serves (plan §2, Phase 2).

Privacy rules baked into the model:
- soft-archive only (`archived_at`) — client records are never hard-deleted
- `upi_id` + default rate/currency exist as the Phase 6 statement-match keys
- documents land in PRIVATE media with UUID filenames; a real name never
  touches disk, and no code path can generate a public URL for them
"""

from __future__ import annotations

import uuid
from pathlib import Path

from django.conf import settings
from django.db import models

from core.models import Currency, Organization, OrgScopedQuerySet
from core.storages import PrivateMediaStorage


class Client(models.Model):
    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="clients")
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True, default="")
    dob = models.DateField(null=True, blank=True)
    phone = models.CharField(max_length=32, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    emergency_contact_name = models.CharField(max_length=100, blank=True, default="")
    emergency_contact_phone = models.CharField(max_length=32, blank=True, default="")

    # Consent (plan §3 / DPDP): flags must reflect a signed/acknowledged
    # notice — consent_on_file_at records when that notice document exists.
    consent_to_email = models.BooleanField(default=False)
    consent_to_text = models.BooleanField(default=False)
    consent_on_file_at = models.DateField(null=True, blank=True)

    # Phase 6 match keys / billing defaults
    default_rate_minor = models.PositiveIntegerField(null=True, blank=True)  # paise/cents
    default_currency = models.CharField(
        max_length=3, choices=Currency.choices, default=Currency.INR
    )

    archived_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = OrgScopedQuerySet.as_manager()

    class Meta:
        ordering = ["last_name", "first_name"]
        indexes = [models.Index(fields=["org", "last_name"])]

    def __str__(self) -> str:
        return self.display_name

    @property
    def display_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None


class ClientUpiId(models.Model):
    """A client's payment identifiers — clients often pay from personal,
    spouse, or business UPI accounts. The Phase 6 statement matcher checks
    ALL of a client's UPI ids (exact match outranks name/amount heuristics)."""

    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="upi_ids")
    value = models.CharField(max_length=255)
    label = models.CharField(
        max_length=100, blank=True, default="", help_text="e.g. Personal, Spouse"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["client", "value"], name="unique_client_upi_id"),
        ]

    def __str__(self) -> str:
        return f"{self.value} ({self.client})"


class DocumentKind(models.TextChoices):
    INTAKE = "INTAKE", "Intake form"
    CONSENT = "CONSENT", "Consent / notice"
    OTHER = "OTHER", "Other"


def client_document_path(instance, filename: str) -> str:
    """UUID filenames under private media — a client's real name never
    appears anywhere on disk."""
    ext = Path(filename).suffix[:20]
    return f"{instance.client_id}/{uuid.uuid4().hex}{ext}"


class ClientDocument(models.Model):
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="documents")
    kind = models.CharField(
        max_length=20, choices=DocumentKind.choices, default=DocumentKind.OTHER
    )
    file = models.FileField(
        storage=PrivateMediaStorage, upload_to=client_document_path, max_length=255
    )
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=128, blank=True, default="")
    size = models.PositiveBigIntegerField(default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_documents",
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self) -> str:
        return f"{self.original_filename} ({self.get_kind_display()})"
