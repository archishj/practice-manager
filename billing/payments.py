"""Payments, allocations, refunds, ledger (plan §4 Phase 6).

Two invariants rule everything here:
1. Payment + Allocation + LedgerEntry happen in ONE transaction — a payment
   can never exist without its ledger row (the SIGKILL gate).
2. The ledger is append-only: corrections are new rows, never edits
   (Django guards + Postgres triggers, same as audit and signed notes).
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone as dj_timezone
from rest_framework.exceptions import ValidationError

from audit.models import Action
from audit.services import audit
from billing.exceptions import BillingConflict
from billing.models import (
    Allocation,
    InvoiceStatus,
    LedgerEntry,
    LedgerType,
    MatchStatus,
    Payment,
    Refund,
    StatementEntry,
)
from clients.models import Client
from core.models import Organization


def derive_payment_status(total_minor: int, allocation_pairs: list[tuple[int, int]]) -> str:
    """ISSUED / PARTIAL / PAID over [(allocated, refunded)] pairs per
    allocation. Pure — the Phase 5 stub's same math, fed real rows now."""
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


def _audit(action: Action, *, request, actor, org, entity_type: str, entity_id) -> None:
    audit(
        action,
        request=request,
        actor=actor,
        org=org,
        entity_type=entity_type,
        entity_id=entity_id,
    )


def _ledger(*, user, org, client, entry_date, type_: LedgerType, amount_minor: int,
            currency: str, memo: str = "", invoice=None) -> LedgerEntry:
    return LedgerEntry.objects.create(
        org=org,
        client=client,
        invoice=invoice,
        entry_date=entry_date,
        type=type_,
        amount_minor=amount_minor,
        currency=currency,
        memo=memo,
        created_by=user,
    )


@transaction.atomic
def record_payment(
    *,
    user,
    org: Organization,
    client: Client,
    amount_minor: int,
    currency: str,
    method: str,
    received_at,
    reference_no: str = "",
    statement_entry: StatementEntry | None = None,
    request=None,
) -> Payment:
    """One payment, one PAYMENT ledger row, one audit row — one transaction.
    No allocation → the remainder is client credit (plan §4)."""
    if reference_no and Payment.objects.filter(org=org, reference_no=reference_no).exists():
        # a non-empty reference is a bank transaction id — recording the same
        # one twice double-counts money in (typically a manual entry followed
        # by the statement arriving later)
        raise BillingConflict(
            "A payment with this reference already exists — verify this isn't "
            "the same bank transaction recorded twice."
        )
    payment = Payment.objects.create(
        org=org,
        client=client,
        amount_minor=amount_minor,
        currency=currency,
        method=method,
        received_at=received_at,
        reference_no=reference_no[:64],
        recorded_by=user,
    )
    _ledger(
        user=user,
        org=org,
        client=client,
        entry_date=dj_timezone.localtime(received_at).date(),
        type_=LedgerType.PAYMENT,
        amount_minor=-amount_minor,
        currency=currency,
        memo=reference_no[:64],
        invoice=None,
    )
    if statement_entry is not None:
        StatementEntry.objects.filter(pk=statement_entry.pk).update(
            payment=payment, match_status=MatchStatus.MATCHED
        )
    _audit(
        Action.PAYMENT_RECORDED,
        request=request,
        actor=user,
        org=org,
        entity_type="payment",
        entity_id=payment.pk,
    )
    return payment


@transaction.atomic
def allocate_payment(
    *, user, payment: Payment, allocations: list[tuple[int, int, int]], request=None
) -> Payment:
    """allocations: [(invoice_id, amount_minor)] resolved and validated here.
    Allocations write no ledger rows — the PAYMENT row already moved the
    client balance; allocation only ties money to charges."""
    locked = Payment.objects.select_for_update().get(pk=payment.pk)

    specs: list[tuple[int, int]] = []
    for invoice_id, amount in allocations:
        invoice = locked.client.invoices.filter(pk=invoice_id, org=locked.org).first()
        if invoice is None:
            raise ValidationError({"allocations": ["Invoice not found for this client."]})
        if invoice.status not in (InvoiceStatus.ISSUED, InvoiceStatus.PARTIAL, InvoiceStatus.PAID):
            raise ValidationError(
                {"allocations": [f"Invoice {invoice.number or '(draft)'} is not issued."]}
            )
        if invoice.currency != locked.currency:
            # plan §6 gate: a USD payment against an INR invoice is refused
            raise ValidationError(
                {"allocations": [
                    f"Invoice {invoice.number} is in {invoice.currency}; "
                    f"this payment is in {locked.currency} — never mixed (plan §0)."
                ]}
            )
        if amount <= 0:
            raise ValidationError({"allocations": ["Allocation amounts must be positive."]})
        if amount > invoice.balance_minor:
            # never a negative invoice balance
            raise BillingConflict(
                f"Allocation exceeds invoice {invoice.number}'s outstanding balance."
            )
        specs.append((invoice.pk, amount))

    total = sum(amount for _, amount in specs)
    if total > locked.amount_minor - locked.allocated_minor:
        raise BillingConflict(
            "Allocation exceeds the payment's unallocated remainder."
        )

    for invoice_id, amount in specs:
        Allocation.objects.create(
            payment=locked,
            invoice_id=invoice_id,
            amount_minor=amount,
            created_by=user,
        )
    _audit(
        Action.PAYMENT_ALLOCATED,
        request=request,
        actor=user,
        org=locked.org,
        entity_type="payment",
        entity_id=locked.pk,
    )
    return locked


@transaction.atomic
def refund_payment(
    *,
    user,
    payment: Payment,
    amount_minor: int,
    reason: str,
    allocation_id: int | None = None,
    request=None,
) -> Refund:
    locked = Payment.objects.select_for_update().get(pk=payment.pk)
    if amount_minor <= 0:
        raise ValidationError({"amount_minor": ["Refund amount must be positive."]})
    if amount_minor > locked.amount_minor - locked.refunded_minor:
        raise BillingConflict("Refund exceeds what was received and not yet returned.")

    allocation = None
    if allocation_id is not None:
        allocation = locked.allocations.filter(pk=allocation_id).first()
        if allocation is None:
            raise ValidationError({"allocation_id": ["Not an allocation of this payment."]})

    refund = Refund.objects.create(
        payment=locked,
        allocation=allocation,
        amount_minor=amount_minor,
        reason=reason[:255],
        recorded_by=user,
    )
    # money returned → the client's owing goes back UP
    _ledger(
        user=user,
        org=locked.org,
        client=locked.client,
        entry_date=dj_timezone.localdate(),
        type_=LedgerType.REFUND,
        amount_minor=amount_minor,
        currency=locked.currency,
        memo=reason[:255],
    )
    _audit(
        Action.PAYMENT_REFUNDED,
        request=request,
        actor=user,
        org=locked.org,
        entity_type="payment",
        entity_id=locked.pk,
    )
    return refund


@transaction.atomic
def relink_statement_entry(
    *, user, entry: StatementEntry, client: Client, request=None
) -> Payment:
    """Move an already-linked entry's payment to a different client. Never
    edits: the original PAYMENT row stays; two ADJUSTMENT rows move the
    balance (plan §6: 'ledger corrections are new entries, never edits')."""
    old_payment = entry.payment
    if old_payment is None:
        raise BillingConflict("This entry is not linked yet — use link instead.")
    if old_payment.allocations.exists():
        # deleting the payment row would cascade its allocations and silently
        # re-open invoice balances — the owner refunds/undoes those first
        raise BillingConflict(
            "This payment still has allocations against invoices — refund them "
            "before re-linking it to another client."
        )

    # capture before the delete below (the row must be gone before creating
    # the replacement, or the duplicate-reference guard fires on its own ref)
    old_attrs = {
        "org": old_payment.org,
        "client": old_payment.client,
        "amount_minor": old_payment.amount_minor,
        "currency": old_payment.currency,
        "method": old_payment.method,
        "received_at": old_payment.received_at,
        "reference_no": old_payment.reference_no,
    }

    # reverse the old client's PAYMENT row, append-only style
    _ledger(
        user=user,
        org=old_attrs["org"],
        client=old_attrs["client"],
        entry_date=dj_timezone.localtime(old_attrs["received_at"]).date(),
        type_=LedgerType.ADJUSTMENT,
        amount_minor=old_attrs["amount_minor"],  # undo the negative PAYMENT
        currency=old_attrs["currency"],
        memo=f"Re-link correction from entry {entry.pk}",
    )
    old_payment.delete()  # replaced below; ledger rows remain as history

    new_payment = record_payment(
        user=user,
        org=old_attrs["org"],
        client=client,
        amount_minor=old_attrs["amount_minor"],
        currency=old_attrs["currency"],
        method=old_attrs["method"],
        received_at=old_attrs["received_at"],
        reference_no=old_attrs["reference_no"],
        request=request,
    )
    StatementEntry.objects.filter(pk=entry.pk).update(payment=new_payment)
    _audit(
        Action.STATEMENT_RELINKED,
        request=request,
        actor=user,
        org=old_attrs["org"],
        entity_type="statement_entry",
        entity_id=entry.pk,
    )
    return new_payment


# --------------------------------------------------------------------------- #
# Read-side: client index, reconciliation
# --------------------------------------------------------------------------- #


def client_money_summary(org: Organization, client: Client) -> dict:
    """The per-client money picture: credit balance + open invoices + the
    '≈ N paid sessions' estimate at the client's default rate (plan §4)."""
    agg = client.ledger_entries.filter(org=org).aggregate(total=Sum("amount_minor"))
    balance = agg["total"] or 0  # + owes, − credit
    open_invoices = client.invoices.filter(
        org=org, status__in=[InvoiceStatus.ISSUED, InvoiceStatus.PARTIAL]
    )
    outstanding_minor = sum(inv.balance_minor for inv in open_invoices)
    credit_minor = max(-balance, 0)
    rate = client.default_rate_minor or 0
    covered_sessions = round(credit_minor / rate) if rate else None
    return {
        "balance_minor": balance,
        "credit_minor": credit_minor,
        "outstanding_minor": outstanding_minor,
        "covered_sessions": covered_sessions if credit_minor > 0 else 0,
        "client_currency": client.default_currency,
    }


def reconciliation_summary(org: Organization) -> dict:
    """Ledger ties per currency: Σ ledger PAYMENT == Σ payments and Σ ledger
    REFUND == Σ refunds (plan §4 gate), plus the review-queue size."""
    currencies: dict[str, dict] = {}

    def bucket(currency: str) -> dict:
        return currencies.setdefault(
            currency,
            {
                "payments_minor": 0,
                "refunds_minor": 0,
                "ledger_payment_minor": 0,
                "ledger_refund_minor": 0,
                "ties": False,
            },
        )

    for row in Payment.objects.filter(org=org).values("currency").annotate(
        total=Sum("amount_minor"), count=Count("id")
    ):
        b = bucket(row["currency"])
        b["payments_minor"] = row["total"] or 0
        b["payment_count"] = row["count"]
    for row in Refund.objects.filter(payment__org=org).values("payment__currency").annotate(
        total=Sum("amount_minor")
    ):
        currencies[row["payment__currency"]]["refunds_minor"] = row["total"] or 0
    for row in (
        LedgerEntry.objects.filter(org=org)
        .values("currency", "type")
        .annotate(total=Sum("amount_minor"))
    ):
        b = bucket(row["currency"])
        if row["type"] == LedgerType.PAYMENT:
            b["ledger_payment_minor"] = -(row["total"] or 0)
        elif row["type"] == LedgerType.REFUND:
            b["ledger_refund_minor"] = row["total"] or 0

    for b in currencies.values():
        b["ties"] = (
            b["ledger_payment_minor"] == b["payments_minor"]
            and b["ledger_refund_minor"] == b["refunds_minor"]
        )

    review_count = StatementEntry.objects.filter(
        statement__org=org, match_status__in=[MatchStatus.UNMATCHED, MatchStatus.SUGGESTED]
    ).count()
    return {"currencies": currencies, "review_queue": review_count}
