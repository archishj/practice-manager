"""Shared fixtures for Phase 1 auth tests."""

from __future__ import annotations

import secrets

import pytest
from django.contrib.auth import get_user_model
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.test import APIClient

from accounts.models import Role
from accounts.tests.test_totp import b32_from_hex, totp


@pytest.fixture
def verified_client():
    """Returns a factory: (client, user) — logged in AND MFA-verified."""

    def _make(
        username: str,
        password: str = "pw-12345678",
        is_superuser: bool = False,
        role: str | None = None,
    ):
        User = get_user_model()
        user = User.objects.create_user(
            username=username, password=password, is_superuser=is_superuser
        )
        if role is not None:
            user.staff_profile.role = role
            user.staff_profile.save()

        device = TOTPDevice.objects.create(
            user=user, name="test-device", confirmed=True, key=secrets.token_hex(20)
        )
        client = APIClient()
        resp = client.post(
            "/api/auth/login/", {"username": username, "password": password}, format="json"
        )
        assert resp.status_code == 200
        assert resp.json() == {"mfa_required": True}

        resp = client.post(
            "/api/auth/mfa/verify/", {"token": totp(b32_from_hex(device.key))}, format="json"
        )
        assert resp.status_code == 200
        return client, user

    return _make


def make_owner(username: str = "owner"):
    """Create an owner (superuser) without logging in — for matrix unit tests."""
    User = get_user_model()
    user = User.objects.create_user(
        username=username, password="pw-12345678", is_superuser=True
    )
    user.staff_profile.role = Role.OWNER
    user.staff_profile.save()
    return user
