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
from core.storages import PrivateMediaStorage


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

    # ---- derived balance (Phase 6: real allocations + refunds) ------------- #

    @property
    def balance_minor(self) -> int:
        """total − Σ allocations + Σ refunds against those allocations.
        Derived, never stored (plan §1: no `paid` boolean — always recomputed)."""
        from django.db.models import Sum

        allocated = self.allocations.aggregate(total=Sum("amount_minor"))["total"] or 0
        refunded = Refund.objects.filter(allocation__invoice=self).aggregate(
            total=Sum("amount_minor")
        )["total"] or 0
        return self.total_minor - allocated + refunded

    @property
    def payment_status(self) -> str:
        """ISSUED / PARTIAL / PAID, derived from real allocation pairs."""
        if self.status not in (InvoiceStatus.ISSUED, InvoiceStatus.PARTIAL, InvoiceStatus.PAID):
            return self.status
        from django.db.models import Sum

        from .payments import derive_payment_status

        pairs = [
            (
                allocation.amount_minor,
                Refund.objects.filter(allocation=allocation).aggregate(
                    total=Sum("amount_minor")
                )["total"]
                or 0,
            )
            for allocation in self.allocations.all()
        ]
        return derive_payment_status(self.total_minor, pairs)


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


class MatchStatus(models.TextChoices):
    UNMATCHED = "UNMATCHED", "Review queue"
    SUGGESTED = "SUGGESTED", "Suggested — needs your OK"
    MATCHED = "MATCHED", "Matched"
    IGNORED = "IGNORED", "Ignored"


class PaymentMethod(models.TextChoices):
    UPI = "UPI", "UPI"
    CARD = "CARD", "Card"
    CASH = "CASH", "Cash"
    CHEQUE = "CHEQUE", "Cheque"
    OTHER = "OTHER", "Other"


class LedgerType(models.TextChoices):
    CHARGE = "CHARGE", "Charge"
    PAYMENT = "PAYMENT", "Payment"
    REFUND = "REFUND", "Refund"
    CREDIT = "CREDIT", "Credit"
    ADJUSTMENT = "ADJUSTMENT", "Adjustment"


class BankStatement(models.Model):
    """One uploaded bank statement file. The file lives in private storage
    (never statically served); sha256 makes re-uploads idempotent."""

    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="statements")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="statements_uploaded"
    )
    original_filename = models.CharField(max_length=255)
    # private storage seam — never statically served (same as client docs)
    file = models.FileField(
        storage=PrivateMediaStorage, upload_to="statements/", max_length=255
    )
    sha256 = models.CharField(max_length=64, db_index=True)
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.INR)
    # any account-holder / period / balance lines found above the table
    metadata_lines = models.JSONField(default=list, blank=True)
    date_from = models.DateField(null=True, blank=True)
    date_to = models.DateField(null=True, blank=True)
    entry_count = models.PositiveIntegerField(default=0)
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-imported_at"]

    def __str__(self) -> str:
        return f"{self.original_filename} ({self.entry_count} entries)"


class StatementEntry(models.Model):
    """One money-in row parsed from a statement. Metadata + parsed hints only
    in logs; the raw narration stays in this table (PHI-adjacent, org-scoped)."""

    statement = models.ForeignKey(BankStatement, on_delete=models.CASCADE, related_name="entries")
    date = models.DateField()
    amount_minor = models.PositiveIntegerField()
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.INR)
    raw_narration = models.TextField(blank=True, default="")
    parsed_payer_name = models.CharField(max_length=255, blank=True, default="")
    parsed_upi_id = models.CharField(max_length=255, blank=True, default="")
    # UPI transaction ids are globally unique — the dedupe key (plan §2).
    # Condition-unique: legacy/blank refs may repeat.
    upi_reference_no = models.CharField(max_length=64, blank=True, default="")
    match_status = models.CharField(
        max_length=12, choices=MatchStatus.choices, default=MatchStatus.UNMATCHED
    )
    suggested_client = models.ForeignKey(
        Client, on_delete=models.SET_NULL, null=True, blank=True, related_name="suggested_entries"
    )
    payment = models.OneToOneField(
        "Payment", on_delete=models.SET_NULL, null=True, blank=True, related_name="statement_entry"
    )

    class Meta:
        ordering = ["-date", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["upi_reference_no"],
                condition=~models.Q(upi_reference_no=""),
                name="unique_statement_upi_reference",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.date} · {self.amount_minor} {self.currency} · {self.parsed_payer_name}"


class Payment(models.Model):
    """Money received from a client. Never edited — corrections are Refund
    rows plus reversing ledger entries (plan §2)."""

    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="payments")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="payments")
    amount_minor = models.PositiveIntegerField()
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.INR)
    method = models.CharField(max_length=10, choices=PaymentMethod.choices)
    received_at = models.DateTimeField()
    reference_no = models.CharField(max_length=64, blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="payments_recorded"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self) -> str:
        return f"{self.client} · {self.amount_minor} {self.currency} ({self.method})"

    # ---- derived: allocation state is never stored -------------------------- #

    @property
    def allocated_minor(self) -> int:
        from django.db.models import Sum

        return self.allocations.aggregate(total=Sum("amount_minor"))["total"] or 0

    @property
    def unallocated_minor(self) -> int:
        """A positive remainder is client credit (plan §4 Phase 6)."""
        return self.amount_minor - self.allocated_minor

    @property
    def refunded_minor(self) -> int:
        from django.db.models import Sum

        return self.refunds.aggregate(total=Sum("amount_minor"))["total"] or 0


class Allocation(models.Model):
    """Payment × invoice: which received money settles which charge.
    Partial and multi-invoice both live here."""

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="allocations")
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="allocations")
    amount_minor = models.PositiveIntegerField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="allocations_made"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["payment", "invoice"], name="unique_payment_invoice"),
        ]

    def __str__(self) -> str:
        return f"{self.amount_minor} of payment {self.payment_id} → invoice {self.invoice_id}"


class Refund(models.Model):
    """Money returned. Reverses a specific allocation when one is given
    (that invoice's balance rises); payment-level otherwise. Always paired
    with a +REFUND ledger entry in the same transaction."""

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    allocation = models.ForeignKey(
        Allocation, on_delete=models.PROTECT, null=True, blank=True, related_name="refunds"
    )
    amount_minor = models.PositiveIntegerField()
    reason = models.CharField(max_length=255, blank=True, default="")
    refunded_at = models.DateTimeField(auto_now_add=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="refunds_recorded"
    )

    class Meta:
        ordering = ["-refunded_at"]

    def __str__(self) -> str:
        return f"Refund {self.amount_minor} on payment {self.payment_id}"


class LedgerEntry(models.Model):
    """Append-only client money statement (plan §2). Signed minor units from
    the client's owing perspective: CHARGE/REFUND raise what they owe (+),
    PAYMENT/CREDIT lower it (−), ADJUSTMENT moves it either way. The client's
    running balance is just the cumulative sum — reconciliation asserts the
    per-currency totals against Payment/Refund tables.

    Two enforcement layers, same as the audit log and signed notes:
    save()/delete() guards here, Postgres UPDATE/DELETE triggers in migration
    0004. Corrections are always NEW rows.
    """

    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="ledger_entries")
    entry_date = models.DateField(db_index=True)
    client = models.ForeignKey(
        Client, on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries"
    )
    invoice = models.ForeignKey(
        Invoice, on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries"
    )
    type = models.CharField(max_length=12, choices=LedgerType.choices, db_index=True)
    amount_minor = models.IntegerField()  # signed
    currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.INR)
    memo = models.CharField(max_length=255, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ledger_entries_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["entry_date", "id"]

    def __str__(self) -> str:
        sign = "+" if self.amount_minor >= 0 else ""
        return f"{self.entry_date} {self.type} {sign}{self.amount_minor} {self.currency}"

    # ---- append-only, layer 1 (layer 2 = triggers, migration 0004) --------- #

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("LedgerEntry is append-only: updates are not permitted.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("LedgerEntry is append-only: deletes are not permitted.")
