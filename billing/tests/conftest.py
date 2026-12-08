"""Shared fixtures for billing tests (Phase 5 gates)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone as dj_timezone

from accounts.models import Role
from accounts.tests.conftest import verified_client  # noqa: F401  (reuse the MFA factory)
from clients.models import Client
from core.models import Currency, Organization
from scheduling.models import Appointment, AppointmentStatus, SessionMode


@pytest.fixture
def org(db):
    return Organization.objects.create(
        name="Billing Practice", default_timezone="Asia/Kolkata", currency="INR"
    )


@pytest.fixture
def owner(verified_client, org):
    """(api_client, user) — OWNER role; full access."""
    return verified_client("boss", is_superuser=True, role=Role.OWNER)


@pytest.fixture
def billing_user(verified_client, org):
    """(api_client, user) — BILLING role; billing.view + billing.manage."""
    return verified_client("bookkeeper", role=Role.BILLING)


@pytest.fixture
def practitioner(verified_client, org):
    """(api_client, user) — PRACTITIONER; no billing actions at all."""
    return verified_client("doctor")


@pytest.fixture
def frontdesk(verified_client, org):
    return verified_client("frontdesk", role=Role.FRONT_DESK)


@pytest.fixture
def make_client(org):
    def _make(first_name="Priya", last_name="Patel", rate_minor=150000, currency=Currency.INR):
        return Client.objects.create(
            org=org,
            first_name=first_name,
            last_name=last_name,
            default_rate_minor=rate_minor,
            default_currency=currency,
        )

    return _make


@pytest.fixture
def make_session(org):
    """A session for the given practitioner user, defaults to completed,
    three days ago."""

    def _make(user, client, status=AppointmentStatus.COMPLETED, days_ago=-3):
        start = dj_timezone.now() + timedelta(days=days_ago)
        return Appointment.objects.create(
            org=org,
            client=client,
            practitioner=user,
            mode=SessionMode.OFFLINE,
            start_at=start,
            end_at=start + timedelta(minutes=50),
            duration_min=50,
            status=status,
        )

    return _make
