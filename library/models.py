"""The practice library (user-requested, post-Phase-6): topic folders holding
uploaded PDFs and external video links — the owner's reference shelf.

Distinct from the `resources` app (rooms/equipment per plan §2): this is
content, not bookable infrastructure. Files use the private-storage seam
(UUID-style names under PRIVATE_MEDIA_ROOT, never statically served, streamed
through an authenticated view) exactly like client documents. Not PHI and
owner-managed, so no per-read audit — one can land later if the library ever
becomes client-facing.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from core.models import Organization
from core.storages import PrivateMediaStorage


class ResourceKind(models.TextChoices):
    PDF = "PDF", "Uploaded PDF"
    LINK = "LINK", "Video / web link"


class ResourceFolder(models.Model):
    """One topic. Flat by design — depth can be added later via a self-FK
    without schema surgery if it's ever wanted."""

    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="library_folders")
    name = models.CharField(max_length=100)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="library_folders_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["org", "name"], name="unique_folder_name_per_org"),
        ]

    def __str__(self) -> str:
        return self.name


class ResourceItem(models.Model):
    """A PDF (uploaded, privately stored) or a video/web link (external URL)
    filed under one folder."""

    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="library_items")
    folder = models.ForeignKey(
        ResourceFolder, on_delete=models.PROTECT, related_name="items"
    )
    kind = models.CharField(max_length=10, choices=ResourceKind.choices)
    title = models.CharField(max_length=255)
    description = models.CharField(max_length=500, blank=True, default="")
    url = models.URLField(blank=True, default="")  # LINK items
    # private storage seam — no public URL can ever exist for these files
    file = models.FileField(
        storage=PrivateMediaStorage, upload_to="library/", max_length=255, blank=True, null=True
    )
    original_filename = models.CharField(max_length=255, blank=True, default="")
    content_type = models.CharField(max_length=128, blank=True, default="")
    size = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="library_items_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.title} ({self.get_kind_display()})"
