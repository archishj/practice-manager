"""Billing: invoices, line items, packages (plan §4 Phase 5).

Money rules (plan §0/§1):
- every amount is an integer in minor units (paise/cents) — never a float;
- an invoice carries exactly ONE currency (INR default, USD supported) and
  never mixes; no FX conversion in-app;
- totals are persisted snapshots recomputed from line items on every draft
  edit — the source of truth is the line rows, the snapshot is what prints.

Numbering (plan §2): assigned only when a draft is ISSUED, incremented under
select_for_update on the org counter row inside the same transaction —
gap-free and never reused. Voided drafts never consumed a number.

The billed-session uniqueness is the AppointmentResource pattern: an
appointment may appear on at most one ACTIVE line item (partial unique
index); voiding an invoice deactivates its lines, which frees the sessions
to be invoiced again while the rows stay for the record.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from clients.models import Client
from core.models import Currency, Organization


class InvoiceStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    ISSUED = "ISSUED", "Issued"
    PARTIAL = "PARTIAL", "Partially paid"  # derived once allocations exist
    PAID = "PAID", "Paid"  # derived
    VOID = "VOID", "Void"


class LineKind(models.TextChoices):
    SESSION = "SESSION", "Session"
    PACKAGE = "PACKAGE", "Package"
    CUSTOM = "CUSTOM", "Custom"


class Invoice(models.Model):
    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="invoices")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="invoices")
    number = models.CharField(max_length=20, blank=True, default="")
    status = models.CharField(
        max_length=10, choices=InvoiceStatus.choices, default=InvoiceStatus.DRAFT, db_index=True
    )
    issue_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.INR)
    subtotal_minor = models.PositiveIntegerField(default=0)  # snapshots, minor units
    total_minor = models.PositiveIntegerField(default=0)
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # blank numbers (drafts/voids) may repeat; real numbers never do,
            # per org (multi-tenant-ready like everything else)
            models.UniqueConstraint(
                fields=["org", "number"],
                condition=~Q(number=""),
                name="unique_invoice_number_per_org",
            ),
        ]

    def __str__(self) -> str:
        label = f"#{self.number}" if self.number else "(draft)"
        return f"Invoice {label} — {self.client} [{self.currency}]"

    # ---- derived balance (Phase 6 lands allocations; stub is exact now) ---- #

    @property
    def balance_minor(self) -> int:
        """total − Σ allocations + Σ refunds. No payments exist in Phase 5,
        so the balance is the full total; Phase 6 replaces this body with the
        real computation (same signature, so callers never change)."""
        return self.total_minor


class InvoiceLineItem(models.Model):
    """One billable row. SESSION lines snapshot the session date so issued
    invoices never mutate when a session is rescheduled (plan §2)."""

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="line_items")
    kind = models.CharField(max_length=10, choices=LineKind.choices, default=LineKind.CUSTOM)
    appointment = models.ForeignKey(
        "scheduling.Appointment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="invoice_lines",
    )
    package_purchase = models.ForeignKey(
        "PackagePurchase",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="line_items",
    )
    description = models.CharField(max_length=255)
    # the session date AT BILLING TIME — survives later reschedules
    service_date = models.DateField(null=True, blank=True)
    quantity = models.PositiveIntegerField(default=1)
    unit_price_minor = models.PositiveIntegerField(default=0)
    total_minor = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            # an appointment is billable on exactly one active line item;
            # voiding the invoice flips active → the session can be re-billed
            models.UniqueConstraint(
                fields=["appointment"],
                condition=Q(active=True),
                name="unique_active_billing_per_appointment",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.description} × {self.quantity}"


class PackagePurchase(models.Model):
    """A prepaid bundle (e.g. 10 sessions at ₹1,500). Billed via a PACKAGE
    line item; redemptions (sessions_used) increment in a later phase when
    completing a session offers to consume a paid session (plan §4 Phase 6)."""

    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="packages")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="packages")
    name = models.CharField(max_length=255)
    sessions_total = models.PositiveIntegerField()
    sessions_used = models.PositiveIntegerField(default=0)
    unit_price_minor = models.PositiveIntegerField()
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.INR)
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="packages",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="packages_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.name} — {self.client} ({self.sessions_used}/{self.sessions_total})"

    @property
    def sessions_remaining(self) -> int:
        return max(self.sessions_total - self.sessions_used, 0)
