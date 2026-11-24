"""Shared fixtures for client tests (Phase 2 gates)."""

from __future__ import annotations

from pathlib import Path

import pytest

from accounts.models import Role
from accounts.tests.conftest import verified_client  # noqa: F401  (reuse the MFA factory)
from clients.models import Client
from core.models import Organization


@pytest.fixture
def org(db):
    return Organization.objects.create(
        name="Test Practice", default_timezone="Asia/Kolkata", currency="INR"
    )


@pytest.fixture
def practitioner(verified_client, org):
    """(api_client, user) — PRACTITIONER role, MFA-verified session."""
    return verified_client("doctor")


@pytest.fixture
def frontdesk(verified_client, org):
    return verified_client("frontdesk", role=Role.FRONT_DESK)


@pytest.fixture
def billing(verified_client, org):
    return verified_client("bookkeeper", role=Role.BILLING)


@pytest.fixture
def make_client(org):
    def _make(first_name="Aarav", last_name="Sharma", **kwargs):
        kwargs.setdefault("phone", "9810012345")
        return Client.objects.create(
            org=org, first_name=first_name, last_name=last_name, **kwargs
        )

    return _make


@pytest.fixture
def media_root():
    """The run's private media root (set by config/settings/test.py)."""
    from django.conf import settings

    return Path(settings.PRIVATE_MEDIA_ROOT)
