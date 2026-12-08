"""Shared fixtures for notes tests (Phase 4 gates)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone as dj_timezone

from accounts.models import Role
from accounts.tests.conftest import verified_client  # noqa: F401  (reuse the MFA factory)
from clients.models import Client
from core.models import Organization
from scheduling.models import Appointment, AppointmentStatus, SessionMode


@pytest.fixture
def org(db):
    return Organization.objects.create(
        name="Notes Practice", default_timezone="Asia/Kolkata", currency="INR"
    )


@pytest.fixture
def practitioner(verified_client, org):
    """(api_client, user) — PRACTITIONER role; the note's author."""
    return verified_client("doctor")


@pytest.fixture
def other_practitioner(verified_client, org):
    return verified_client("colleague")


@pytest.fixture
def frontdesk(verified_client, org):
    return verified_client("frontdesk", role=Role.FRONT_DESK)


@pytest.fixture
def auditor(verified_client, org):
    return verified_client("auditor01", role=Role.AUDITOR)


@pytest.fixture
def owner(verified_client, org):
    return verified_client("boss", is_superuser=True, role=Role.OWNER)


@pytest.fixture
def make_client(org):
    def _make(first_name="Aarav", last_name="Sharma", **kwargs):
        return Client.objects.create(
            org=org, first_name=first_name, last_name=last_name, **kwargs
        )

    return _make


@pytest.fixture
def make_appointment(org, make_client):
    """An appointment for the given practitioner user (defaults: tomorrow)."""

    def _make(user, status=AppointmentStatus.SCHEDULED, days_ahead=1, client=None):
        if client is None:
            client = make_client()
        start = dj_timezone.now() + timedelta(days=days_ahead)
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


@pytest.fixture
def note_id(practitioner, make_appointment):
    """A freshly created DRAFT note via the API — returns (api, user, note dict)."""
    api, user = practitioner
    appointment = make_appointment(user)
    resp = api.post(
        f"/api/appointments/{appointment.pk}/note/",
        {"template": "FREEFORM", "content": "Client arrived on time."},
        format="json",
    )
    assert resp.status_code == 201
    return api, user, resp.json()
