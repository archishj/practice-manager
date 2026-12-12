"""Core models: the tenant root and the org-scoping query pattern (plan §0/§2)."""

from __future__ import annotations

from django.db import models


class Organization(models.Model):
    """Tenant root. Every org-scoped model gets an FK to this table so the
    single-practice app can become multi-tenant later without rework."""

    name = models.CharField(max_length=200, unique=True)
    default_timezone = models.CharField(max_length=64, default="UTC")  # IANA zone
    currency = models.CharField(max_length=3, default="USD")
    # Invoice numbering counter: incremented under select_for_update when a
    # draft is ISSUED, in the same transaction — gap-free, no reuse (plan §2).
    invoice_seq = models.PositiveIntegerField(default=0)
    # Statement-import amount band (nullable): when either bound is set,
    # imported credits outside the band land as IGNORED — imported for the
    # record, kept out of the review queue. Minor units of the statement's
    # declared currency.
    import_min_minor = models.PositiveIntegerField(null=True, blank=True)
    import_max_minor = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "organization (practice)"
        verbose_name_plural = "organizations (practices)"

    def __str__(self) -> str:
        return self.name


class OrgScopedQuerySet(models.QuerySet):
    """Base queryset for org-scoped models, used from Phase 1 on.

    Every org-scoped list endpoint will resolve the org once from the
    authenticated session (never from request input) and filter through this,
    so a forgotten WHERE can never leak another practice's rows (plan §3).
    """

    def for_org(self, org: Organization):
        return self.filter(org=org)


class Currency(models.TextChoices):
    """Currencies the practice bills in (plan §0: INR default, USD supported)."""

    INR = "INR", "Indian Rupee (₹)"
    USD = "USD", "US Dollar ($)"
