"""Request/response validation for the auth endpoints."""

from __future__ import annotations

from rest_framework import serializers


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class MfaVerifySerializer(serializers.Serializer):
    token = serializers.RegexField(r"^\d{6,8}$")


class StaffSerializer(serializers.Serializer):
    """Owner-only staff listing. Deliberately minimal: no PII beyond basics."""

    username = serializers.CharField()
    first_name = serializers.CharField()
    last_name = serializers.CharField()
    email = serializers.EmailField()
    role = serializers.SerializerMethodField()
    mfa_enrolled = serializers.SerializerMethodField()

    def get_role(self, user) -> str | None:
        profile = getattr(user, "staff_profile", None)
        return profile.role if profile else None

    def get_mfa_enrolled(self, user) -> bool:
        from django_otp.plugins.otp_totp.models import TOTPDevice

        return TOTPDevice.objects.filter(user=user, confirmed=True).exists()
