"""Billing serializers. Money crosses the wire two ways (plan §0): integer
minor units (`*_minor`) for exact arithmetic, and a preformatted display
string (`*_display`) with Indian grouping for INR — the SPA may use either.
"""

from __future__ import annotations

from rest_framework import serializers

from core.models import Currency
from core.money import format_cents
from scheduling.serializers import AppointmentSerializer

from .models import (
    Allocation,
    BankStatement,
    Invoice,
    InvoiceLineItem,
    LedgerEntry,
    LineKind,
    PackagePurchase,
    Payment,
    Refund,
    StatementEntry,
)


class LineSpecSerializer(serializers.Serializer):
    """One line of a create/update payload. Per-kind required fields are
    enforced in validate(); database semantics (org scoping, billability,
    billed-uniqueness) live in services."""

    kind = serializers.ChoiceField(choices=LineKind.choices)
    appointment_id = serializers.IntegerField(required=False, allow_null=True)
    description = serializers.CharField(required=False, allow_blank=True, max_length=255)
    quantity = serializers.IntegerField(required=False, min_value=1, default=1)
    unit_price_minor = serializers.IntegerField(required=False, min_value=0, allow_null=True)
    sessions_total = serializers.IntegerField(required=False, min_value=1, allow_null=True)

    def validate(self, data):
        kind = data["kind"]
        if kind == LineKind.SESSION and not data.get("appointment_id"):
            raise serializers.ValidationError("SESSION lines need appointment_id.")
        if kind == LineKind.CUSTOM and (
            not data.get("description") or data.get("unit_price_minor") is None
        ):
            raise serializers.ValidationError("CUSTOM lines need description and unit_price_minor.")
        if kind == LineKind.PACKAGE and (
            not data.get("sessions_total") or data.get("unit_price_minor") is None
        ):
            raise serializers.ValidationError(
                "PACKAGE lines need sessions_total and unit_price_minor."
            )
        return data


class CreateInvoiceSerializer(serializers.Serializer):
    client_id = serializers.IntegerField()
    currency = serializers.ChoiceField(
        choices=Currency.choices, required=False, allow_null=True, default=None
    )
    due_date = serializers.DateField(required=False, allow_null=True, default=None)
    items = LineSpecSerializer(many=True, allow_empty=False)


class UpdateInvoiceSerializer(serializers.Serializer):
    """Draft edits: `items` is a full-list replace (like client upi_ids)."""

    items = LineSpecSerializer(many=True, required=False, allow_empty=True)
    due_date = serializers.DateField(required=False, allow_null=True, default=None)


class VoidInvoiceSerializer(serializers.Serializer):
    reason = serializers.CharField(required=True, allow_blank=False, max_length=255)


class LineItemSerializer(serializers.ModelSerializer):
    appointment_id = serializers.IntegerField(read_only=True, allow_null=True)
    package_purchase_id = serializers.SerializerMethodField()
    total_display = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceLineItem
        fields = (
            "id",
            "kind",
            "appointment_id",
            "package_purchase_id",
            "description",
            "service_date",
            "quantity",
            "unit_price_minor",
            "total_minor",
            "total_display",
            "active",
        )

    def get_package_purchase_id(self, obj) -> int | None:
        return obj.package_purchase_id

    def get_total_display(self, obj) -> str:
        return format_cents(obj.total_minor, obj.invoice.currency)


class PackageSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.display_name", read_only=True)
    sessions_remaining = serializers.IntegerField(read_only=True)
    total_minor = serializers.SerializerMethodField()

    class Meta:
        model = PackagePurchase
        fields = (
            "id",
            "client_id",
            "client_name",
            "name",
            "sessions_total",
            "sessions_used",
            "sessions_remaining",
            "unit_price_minor",
            "total_minor",
            "currency",
            "invoice_id",
            "created_at",
        )

    def get_total_minor(self, obj) -> int:
        return obj.sessions_total * obj.unit_price_minor


class InvoiceListSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.display_name", read_only=True)
    total_display = serializers.SerializerMethodField()
    balance_minor = serializers.IntegerField(read_only=True)
    payment_status = serializers.CharField(read_only=True)
    has_canceled_sessions = serializers.BooleanField(read_only=True, default=False)

    class Meta:
        model = Invoice
        fields = (
            "id",
            "number",
            "client_id",
            "client_name",
            "status",
            "payment_status",
            "currency",
            "total_minor",
            "total_display",
            "balance_minor",
            "issue_date",
            "due_date",
            "has_canceled_sessions",
            "created_at",
            "updated_at",
        )

    def get_total_display(self, obj) -> str:
        return format_cents(obj.total_minor, obj.currency)


class InvoiceDetailSerializer(InvoiceListSerializer):
    line_items = LineItemSerializer(many=True, read_only=True)
    subtotal_display = serializers.SerializerMethodField()
    voided_at = serializers.DateTimeField(read_only=True)
    void_reason = serializers.CharField(read_only=True)

    class Meta(InvoiceListSerializer.Meta):
        fields = InvoiceListSerializer.Meta.fields + (
            "subtotal_minor",
            "subtotal_display",
            "voided_at",
            "void_reason",
            "line_items",
        )

    def get_subtotal_display(self, obj) -> str:
        return format_cents(obj.subtotal_minor, obj.currency)


# Re-exported for the unbilled picker: the same appointment payload the
# calendar consumes, so the SPA reuses one type.
UnbilledSessionSerializer = AppointmentSerializer


# --------------------------------------------------------------------------- #
# Phase 6 — statements, payments, ledger, analytics
# --------------------------------------------------------------------------- #


class StatementEntrySerializer(serializers.ModelSerializer):
    statement_id = serializers.IntegerField(read_only=True)
    suggested_client_id = serializers.IntegerField(read_only=True, allow_null=True)
    suggested_client_name = serializers.CharField(
        source="suggested_client.display_name", read_only=True, default=None
    )
    amount_display = serializers.SerializerMethodField()
    linked_client_name = serializers.CharField(
        source="payment.client.display_name", read_only=True, default=None
    )
    linked_payment_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = StatementEntry
        fields = (
            "id",
            "statement_id",
            "date",
            "amount_minor",
            "amount_display",
            "currency",
            "raw_narration",
            "parsed_payer_name",
            "parsed_upi_id",
            "upi_reference_no",
            "match_status",
            "suggested_client_id",
            "suggested_client_name",
            "linked_client_name",
            "linked_payment_id",
        )

    def get_amount_display(self, obj) -> str:
        return format_cents(obj.amount_minor, obj.currency)


class BankStatementSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.CharField(source="uploaded_by.username", read_only=True)

    class Meta:
        model = BankStatement
        fields = (
            "id",
            "original_filename",
            "currency",
            "metadata_lines",
            "date_from",
            "date_to",
            "entry_count",
            "uploaded_by_name",
            "imported_at",
        )


class AllocationSerializer(serializers.ModelSerializer):
    invoice_id = serializers.IntegerField(read_only=True)
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)
    invoice_balance_minor = serializers.SerializerMethodField()

    class Meta:
        model = Allocation
        fields = ("id", "invoice_id", "invoice_number", "amount_minor", "invoice_balance_minor")

    def get_invoice_balance_minor(self, obj) -> int:
        return obj.invoice.balance_minor


class RefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = ("id", "amount_minor", "reason", "refunded_at", "allocation_id")


class PaymentSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.display_name", read_only=True)
    amount_display = serializers.SerializerMethodField()
    statement_entry_id = serializers.IntegerField(read_only=True, allow_null=True)
    allocated_minor = serializers.SerializerMethodField()
    unallocated_minor = serializers.SerializerMethodField()
    refunded_minor = serializers.SerializerMethodField()
    allocations = AllocationSerializer(many=True, read_only=True)
    refunds = RefundSerializer(many=True, read_only=True)

    class Meta:
        model = Payment
        fields = (
            "id",
            "client_id",
            "client_name",
            "amount_minor",
            "amount_display",
            "currency",
            "method",
            "received_at",
            "reference_no",
            "statement_entry_id",
            "allocated_minor",
            "unallocated_minor",
            "refunded_minor",
            "allocations",
            "refunds",
            "created_at",
        )

    def get_amount_display(self, obj) -> str:
        return format_cents(obj.amount_minor, obj.currency)

    def get_allocated_minor(self, obj) -> int:
        return obj.allocated_minor

    def get_unallocated_minor(self, obj) -> int:
        return obj.unallocated_minor

    def get_refunded_minor(self, obj) -> int:
        return obj.refunded_minor


class LedgerEntrySerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.display_name", read_only=True, default=None)
    invoice_number = serializers.CharField(source="invoice.number", read_only=True, default=None)
    amount_display = serializers.SerializerMethodField()
    running_balance_minor = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = LedgerEntry
        fields = (
            "id",
            "entry_date",
            "type",
            "client_id",
            "client_name",
            "invoice_id",
            "invoice_number",
            "amount_minor",
            "amount_display",
            "currency",
            "memo",
            "running_balance_minor",
            "created_at",
        )

    def get_amount_display(self, obj) -> str:
        return format_cents(obj.amount_minor, obj.currency)
