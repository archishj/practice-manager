"""Role-scoped serializers (plan §3): the serializer chosen per role decides
what a role may EVER receive. A front-desk payload simply has no field for
DOB, emergency contacts, or UPI ids; a billing payload has no demographic
fields at all. Not hidden in the UI — absent from the data.
"""

from __future__ import annotations

from decimal import Decimal

from django.core.validators import RegexValidator
from rest_framework import serializers

from core.money import from_cents, to_cents

from .models import Client, ClientDocument, ClientUpiId, DocumentKind

UPI_VALIDATOR = RegexValidator(
    regex=r"^[\w.\-]{2,}@[a-zA-Z]{2,}$",
    message="Enter a valid UPI ID, e.g. aarav@okhdfcbank.",
)


class ClientUpiIdSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClientUpiId
        fields = ("id", "value", "label")


class ClientUpiIdWriteSerializer(serializers.Serializer):
    value = serializers.CharField(max_length=255, validators=[UPI_VALIDATOR])
    label = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class ClientContactSerializer(serializers.ModelSerializer):
    """Front desk / auditor: scheduling-relevant contact info only."""

    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = Client
        fields = (
            "id",
            "first_name",
            "last_name",
            "display_name",
            "phone",
            "email",
            "consent_to_email",
            "consent_to_text",
            "archived_at",
        )


class ClientBillingSerializer(serializers.ModelSerializer):
    """Billing: payment-relevant fields only — no demographics."""

    display_name = serializers.CharField(read_only=True)
    upi_ids = serializers.SerializerMethodField()

    class Meta:
        model = Client
        fields = (
            "id",
            "display_name",
            "phone",
            "upi_ids",
            "default_rate_minor",
            "default_currency",
            "archived_at",
        )

    def get_upi_ids(self, obj) -> list[str]:
        return [u.value for u in obj.upi_ids.all()]


class ClientFullSerializer(serializers.ModelSerializer):
    """Practitioner / owner: everything."""

    display_name = serializers.CharField(read_only=True)
    upi_ids = ClientUpiIdSerializer(many=True, read_only=True)
    default_rate = serializers.SerializerMethodField()

    class Meta:
        model = Client
        fields = (
            "id",
            "first_name",
            "last_name",
            "display_name",
            "dob",
            "phone",
            "email",
            "emergency_contact_name",
            "emergency_contact_phone",
            "consent_to_email",
            "consent_to_text",
            "consent_on_file_at",
            "upi_ids",
            "default_rate_minor",
            "default_currency",
            "default_rate",
            "archived_at",
            "created_at",
        )

    def get_default_rate(self, obj) -> str | None:
        if obj.default_rate_minor is None:
            return None
        return str(from_cents(obj.default_rate_minor).quantize(Decimal("0.01")))


class ClientWriteSerializer(serializers.ModelSerializer):
    """Create/update input. `default_rate` arrives as a decimal string
    (e.g. "1500.00") and is stored as integer minor units — never a float.
    `upi_ids` is a full-list replace (empty list clears)."""

    default_rate = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True, write_only=True
    )
    upi_ids = ClientUpiIdWriteSerializer(many=True, required=False, allow_empty=True)

    class Meta:
        model = Client
        fields = (
            "first_name",
            "last_name",
            "dob",
            "phone",
            "email",
            "emergency_contact_name",
            "emergency_contact_phone",
            "consent_to_email",
            "consent_to_text",
            "consent_on_file_at",
            "upi_ids",
            "default_currency",
            "default_rate",
        )
        extra_kwargs = {
            "first_name": {"required": True},
        }

    def validate_upi_ids(self, rows):
        """One VPA belongs to one client: a value already registered to
        ANOTHER client in this practice is refused — two claims on the same
        id would make statement auto-matching ambiguous."""
        org = self.context.get("org")
        if org is None:
            return rows
        seen: set[str] = set()
        for row in rows:
            value = str(row.get("value", "")).strip().lower()
            if not value or value in seen:
                continue
            seen.add(value)
            clash = ClientUpiId.objects.filter(client__org=org, value__iexact=row["value"])
            if self.instance is not None:
                clash = clash.exclude(client=self.instance)
            if clash.exists():
                raise serializers.ValidationError(
                    f"The UPI id {row['value']} is already registered to another "
                    "client — one id belongs to one client."
                )
        return rows

    def _apply_rate(self, validated_data):
        if "default_rate" in validated_data:
            rate = validated_data.pop("default_rate")
            validated_data["default_rate_minor"] = to_cents(rate) if rate is not None else None
        return validated_data

    def _sync_upi_ids(self, client, upi_rows):
        client.upi_ids.all().delete()
        for row in upi_rows:
            ClientUpiId.objects.create(
                client=client, value=row["value"], label=row.get("label", "")
            )

    def create(self, validated_data):
        upi_rows = validated_data.pop("upi_ids", [])
        client = super().create(self._apply_rate(validated_data))
        self._sync_upi_ids(client, upi_rows)
        return client

    def update(self, instance, validated_data):
        upi_rows = validated_data.pop("upi_ids", [])
        client = super().update(instance, self._apply_rate(validated_data))
        self._sync_upi_ids(client, upi_rows)
        return client


class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClientDocument
        fields = ("id", "kind", "original_filename", "content_type", "size", "uploaded_at")


MAX_UPLOAD_BYTES = 20 * 1024 * 1024
BLOCKED_EXTENSIONS = (".html", ".htm", ".svg")


class DocumentUploadSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(
        choices=DocumentKind.choices, required=False, default=DocumentKind.OTHER
    )
    file = serializers.FileField()

    def validate_file(self, file):
        if file.size > MAX_UPLOAD_BYTES:
            raise serializers.ValidationError("File exceeds the 20 MB limit.")
        name = (file.name or "").lower()
        if name.endswith(BLOCKED_EXTENSIONS):
            raise serializers.ValidationError(
                "Markup or active-content uploads are not accepted."
            )
        return file
