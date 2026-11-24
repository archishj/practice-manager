"""Staff accounts: who uses the system and what they may do (plan §3 RBAC)."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from core.models import Organization


class Role(models.TextChoices):
    OWNER = "OWNER", "Owner"
    ADMIN = "ADMIN", "Admin"
    PRACTITIONER = "PRACTITIONER", "Practitioner"
    FRONT_DESK = "FRONT_DESK", "Front desk"
    BILLING = "BILLING", "Billing"
    AUDITOR = "AUDITOR", "Auditor"


class StaffProfile(models.Model):
    """One per User; carries the org and role the policy engine checks.

    v1 ships polished UI for the practitioner/owner only (plan §0) — the other
    roles exist so adding limited staff later is a data change, not a rebuild.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="staff_profile",
    )
    org = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="staff",
    )
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.PRACTITIONER)
    timezone = models.CharField(max_length=64, default="UTC")  # IANA zone (plan §2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "staff profile"
        verbose_name_plural = "staff profiles"

    def __str__(self) -> str:
        return f"{self.user.username} ({self.get_role_display()})"
