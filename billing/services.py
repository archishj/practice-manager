"""Billing service layer — the ONLY path that writes invoices (same
one-enforcement-point rule as scheduling and notes). All money is integer
minor units; totals are recomputed from line rows inside the same
transactions as their audits (plan §3).

Numbering (plan §2): the number is minted only when a draft is ISSUED, from
the org counter row locked with select_for_update in the same transaction —
gap-free, no duplicates. A voided draft never had a number.

Billed-session uniqueness: the partial unique index on InvoiceLineItem is
the hard guarantee; the pre-check here turns the race into a friendly 409.
"""

from __future__ import annotations

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.utils import timezone as dj_timezone
from rest_framework.exceptions import ValidationError

from audit.models import Action
from audit.services import audit
from clients.models import Client
from core.models import Organization
from scheduling.models import Appointment, AppointmentStatus

from .exceptions import BillingConflict
from .models import Invoice, InvoiceLineItem, InvoiceStatus, LineKind, PackagePurchase

BILLABLE_STATUSES = (AppointmentStatus.COMPLETED, AppointmentStatus.NO_SHOW)
DEFAULT_DUE_DAYS = 7


def derive_status(total_minor: int, allocation_pairs: list[tuple[int, int]]) -> str:
    """PARTIAL/PAID derivation, stubbed + unit-tested now (plan §4 Phase 5).

    allocation_pairs = [(allocated_minor, refunded_minor)] per payment —
    Phase 6 feeds real Allocation/Refund rows into this same function.
    balance = total − Σ allocated + Σ refunded.
    """
    if total_minor <= 0:
        return InvoiceStatus.PAID
    allocated = sum(a for a, _ in allocation_pairs)
    refunded = sum(r for _, r in allocation_pairs)
    balance = total_minor - allocated + refunded
    if balance <= 0:
        return InvoiceStatus.PAID
    if balance >= total_minor:
        return InvoiceStatus.ISSUED
    return InvoiceStatus.PARTIAL


def has_canceled_sessions(invoice: Invoice) -> bool:
    """A canceled session sitting on an active line of this invoice (plan §2:
    canceling never cascades — billing surfaces a warning instead)."""
    return invoice.line_items.filter(
        active=True, appointment__status=AppointmentStatus.CANCELED
    ).exists()


def unbilled_sessions(org: Organization, client_id: int | None = None):
    """Completed/no-show sessions not on any active invoice line — the picker
    pool (plan §7.1: no-shows are billable, the owner's call)."""
    from django.db.models import Exists, OuterRef

    billed = InvoiceLineItem.objects.filter(appointment=OuterRef("pk"), active=True)
    queryset = (
        Appointment.objects.filter(org=org, status__in=BILLABLE_STATUSES)
        .filter(~Exists(billed))
        .select_related("client", "practitioner")
    )
    if client_id is not None:
        queryset = queryset.filter(client_id=client_id)
    return queryset.order_by("start_at")


def _audit_invoice(action: Action, *, request, actor, invoice: Invoice) -> None:
    audit(
        action,
        request=request,
        actor=actor,
        org=invoice.org,
        entity_type="invoice",
        entity_id=invoice.pk,
    )


def _resolve_client(org: Organization, client_id: int) -> Client:
    try:
        return Client.objects.get(pk=client_id, org=org)
    except Client.DoesNotExist as exc:
        raise ValidationError({"client_id": ["Client not found in this practice."]}) from exc


def _session_line_kwargs(invoice: Invoice, client: Client, spec: dict) -> dict:
    """Validate one SESSION spec against the database and build line kwargs."""
    try:
        appointment = Appointment.objects.select_related("client").get(
            pk=spec["appointment_id"], org=invoice.org
        )
    except Appointment.DoesNotExist as exc:
        raise ValidationError({"items": ["Session not found in this practice."]}) from exc

    if appointment.client_id != client.pk:
        raise ValidationError({"items": ["That session belongs to a different client."]})
    if appointment.status not in BILLABLE_STATUSES:
        raise ValidationError(
            {"items": [f"That session ({appointment.get_status_display()}) is not billable."]}
        )
    if InvoiceLineItem.objects.filter(appointment=appointment, active=True).exists():
        raise BillingConflict("That session is already on another invoice.")

    unit_price = spec.get("unit_price_minor")
    if unit_price is None:
        if client.default_currency == invoice.currency and client.default_rate_minor:
            unit_price = client.default_rate_minor
        else:
            raise ValidationError(
                {"items": ["unit_price_minor is required for this session "
                           "(the client's default rate is in another currency)."]}
            )

    # the snapshot: the session date at billing time, in the practice's tz —
    # issued invoices never mutate when a session is rescheduled (plan §2)
    org_tz = ZoneInfo(invoice.org.default_timezone)
    service_date = appointment.start_at.astimezone(org_tz).date()
    description = spec.get("description") or f"Therapy session — {service_date:%d %b %Y}"
    quantity = spec.get("quantity") or 1
    return {
        "kind": LineKind.SESSION,
        "appointment": appointment,
        "description": description,
        "service_date": service_date,
        "quantity": quantity,
        "unit_price_minor": unit_price,
        "total_minor": quantity * unit_price,
    }


def _apply_items(invoice: Invoice, user, client: Client, items: list[dict]) -> None:
    """Insert the full line-item set for a draft (replacing happens in
    update_draft, which clears rows first)."""
    for spec in items:
        kind = spec["kind"]
        if kind == LineKind.SESSION:
            kwargs = _session_line_kwargs(invoice, client, spec)
            try:
                InvoiceLineItem.objects.create(invoice=invoice, **kwargs)
            except IntegrityError as exc:
                # the partial unique index won the race — friendly 409
                raise BillingConflict("That session is already on another invoice.") from exc
        elif kind == LineKind.CUSTOM:
            quantity = spec.get("quantity") or 1
            unit_price = spec["unit_price_minor"]
            InvoiceLineItem.objects.create(
                invoice=invoice,
                kind=LineKind.CUSTOM,
                description=spec["description"],
                quantity=quantity,
                unit_price_minor=unit_price,
                total_minor=quantity * unit_price,
            )
        elif kind == LineKind.PACKAGE:
            sessions_total = spec["sessions_total"]
            unit_price = spec["unit_price_minor"]
            name = spec.get("description") or "Session package"
            package = PackagePurchase.objects.create(
                org=invoice.org,
                client=client,
                name=name,
                sessions_total=sessions_total,
                unit_price_minor=unit_price,
                currency=invoice.currency,
                invoice=invoice,
                created_by=user,
            )
            InvoiceLineItem.objects.create(
                invoice=invoice,
                kind=LineKind.PACKAGE,
                package_purchase=package,
                description=package.name,
                quantity=sessions_total,
                unit_price_minor=unit_price,
                total_minor=sessions_total * unit_price,
            )


def _snapshot_totals(invoice: Invoice) -> None:
    subtotal = sum(line.total_minor for line in invoice.line_items.filter(active=True))
    invoice.subtotal_minor = subtotal
    invoice.total_minor = subtotal  # no tax/discount lines in v1


@transaction.atomic
def create_invoice(
    *,
    user,
    org: Organization,
    client_id: int,
    currency: str | None,
    items: list[dict],
    due_date=None,
    request=None,
) -> Invoice:
    client = _resolve_client(org, client_id)
    invoice = Invoice.objects.create(
        org=org,
        client=client,
        currency=currency or client.default_currency,
        due_date=due_date,
    )
    _apply_items(invoice, user, client, items)
    _snapshot_totals(invoice)
    invoice.save(update_fields=["subtotal_minor", "total_minor", "updated_at"])
    _audit_invoice(Action.INVOICE_CREATED, request=request, actor=user, invoice=invoice)
    return invoice


@transaction.atomic
def update_draft(
    *, user, invoice: Invoice, items: list[dict] | None, due_date=None, request=None
) -> Invoice:
    locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if locked.status != InvoiceStatus.DRAFT:
        raise BillingConflict("Only drafts can be edited — issue or void instead.")

    if items is not None:
        # Draft lines are ephemeral (never issued): full replace. The
        # packages this draft minted go with their lines; a fresh set is
        # created from the new specs.
        locked.line_items.all().delete()
        PackagePurchase.objects.filter(invoice=locked).delete()
        _apply_items(locked, user, locked.client, items)

    if due_date is not None:
        locked.due_date = due_date

    _snapshot_totals(locked)
    locked.save()
    _audit_invoice(Action.INVOICE_UPDATED, request=request, actor=user, invoice=locked)
    return locked


@transaction.atomic
def issue_invoice(*, user, invoice: Invoice, request=None) -> Invoice:
    locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if locked.status != InvoiceStatus.DRAFT:
        raise BillingConflict("This invoice is already issued or void.")

    # Gap-free numbering: lock the counter row, bump it, mint the number —
    # all in this transaction, so a rollback can never leave a gap (plan §2).
    org = Organization.objects.select_for_update().get(pk=locked.org_id)
    org.invoice_seq += 1
    org.save(update_fields=["invoice_seq"])

    today = dj_timezone.localdate()
    locked.number = f"{org.invoice_seq:04d}"
    locked.issue_date = today
    if locked.due_date is None:
        locked.due_date = today + timedelta(days=DEFAULT_DUE_DAYS)
    locked.status = InvoiceStatus.ISSUED
    locked.save(update_fields=["number", "issue_date", "due_date", "status", "updated_at"])

    # the charge lands on the client's ledger in the same transaction
    from .models import LedgerEntry, LedgerType

    LedgerEntry.objects.create(
        org=locked.org,
        client=locked.client,
        invoice=locked,
        entry_date=today,
        type=LedgerType.CHARGE,
        amount_minor=locked.total_minor,
        currency=locked.currency,
        memo=f"Invoice #{locked.number}",
        created_by=user,
    )
    _audit_invoice(Action.INVOICE_ISSUED, request=request, actor=user, invoice=locked)
    return locked


@transaction.atomic
def void_invoice(*, user, invoice: Invoice, reason: str, request=None) -> Invoice:
    locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
    if locked.status == InvoiceStatus.VOID:
        raise BillingConflict("This invoice is already void.")

    # Phase 6 guard: ISSUED → VOID only when nothing is still applied —
    # net allocations (allocated − refunded against them) must be zero
    # (plan §2). Fully refunded or never-paid invoices void cleanly.
    from django.db.models import Sum

    from .models import Refund

    if locked.status == InvoiceStatus.ISSUED:
        allocated = locked.allocations.aggregate(total=Sum("amount_minor"))["total"] or 0
        refunded = (
            Refund.objects.filter(allocation__invoice=locked).aggregate(
                total=Sum("amount_minor")
            )["total"]
            or 0
        )
        if allocated - refunded > 0:
            raise BillingConflict(
                "Money from this invoice is still applied — refund it before voiding."
            )
    locked.status = InvoiceStatus.VOID
    locked.voided_at = dj_timezone.now()
    locked.void_reason = reason
    # deactivate (never delete): the record stays, the sessions are free to
    # be invoiced again — same pattern as room bookings
    InvoiceLineItem.objects.filter(invoice=locked).update(active=False)
    locked.save(update_fields=["status", "voided_at", "void_reason", "updated_at"])

    # An issued invoice already charged the client's ledger — reverse it with
    # an ADJUSTMENT (append-only: the CHARGE row stays, history intact).
    if locked.number:
        from .models import LedgerEntry, LedgerType

        LedgerEntry.objects.create(
            org=locked.org,
            client=locked.client,
            invoice=locked,
            entry_date=dj_timezone.localdate(),
            type=LedgerType.ADJUSTMENT,
            amount_minor=-locked.total_minor,
            currency=locked.currency,
            memo=f"Void reversal — invoice #{locked.number}: {reason[:180]}",
            created_by=user,
        )
    _audit_invoice(Action.INVOICE_VOIDED, request=request, actor=user, invoice=locked)
    return locked
