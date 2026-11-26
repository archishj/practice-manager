"""Shared fixtures for the google_sync tests (Phase 3.5)."""

from __future__ import annotations

import pytest

from accounts.tests.conftest import verified_client  # noqa: F401
from clients.tests.conftest import make_client  # noqa: F401  (org fixture included)
from core.models import Organization
from scheduling.services import create_appointment
from scheduling.tests.conftest import ist_slot


@pytest.fixture
def org(db):
    return Organization.objects.create(
        name="Sync Practice", default_timezone="Asia/Kolkata", currency="INR"
    )


@pytest.fixture
def practitioner(verified_client, org):
    return verified_client("doctor")


@pytest.fixture
def connection(user_factory, org):
    """A connected Google account (tokens fake but really encrypted)."""
    from google_sync.models import GoogleConnection

    user = user_factory()
    conn = GoogleConnection(
        user=user,
        google_email="owner@example.test",
        calendar_id="primary",
    )
    conn.set_tokens("fake-refresh-token", "fake-access-token", expires_in=3600)
    conn.save()
    return conn


@pytest.fixture
def user_factory(org):
    from django.contrib.auth import get_user_model

    def _make(username="owner"):
        return get_user_model().objects.create_user(username=username)

    return _make


@pytest.fixture
def appointment(practitioner, make_client, org):
    """(api_client, user, appointment) — a bookable OFFLINE session."""
    api, user = practitioner
    from scheduling.models import SessionMode

    return create_appointment(
        org=org,
        client=make_client("Sync"),
        practitioner=user,
        mode=SessionMode.OFFLINE,
        start_at=ist_slot(7, 15, 0),
        duration_min=50,
    ), user, api


@pytest.mark.django_db
def _noop():
    pass
