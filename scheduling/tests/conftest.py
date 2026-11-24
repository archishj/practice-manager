"""Shared fixtures for scheduling tests (Phase 3 gates)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone as dj_timezone

from accounts.models import Role
from accounts.tests.conftest import verified_client  # noqa: F401  (reuse the MFA factory)
from clients.models import Client
from core.models import Organization
from resources.models import AvailabilityRule, Resource

IST = ZoneInfo("Asia/Kolkata")
UTC = UTC


@pytest.fixture
def org(db):
    return Organization.objects.create(
        name="Sched Practice", default_timezone="Asia/Kolkata", currency="INR"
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
        return Client.objects.create(
            org=org, first_name=first_name, last_name=last_name, **kwargs
        )

    return _make


@pytest.fixture
def room_a(org):
    """Room A: Mon–Fri 09:00–19:00 (configured-hours example)."""
    room = Resource.objects.create(org=org, name="Room A")
    for weekday in range(5):
        AvailabilityRule.objects.create(
            resource=room, weekday=weekday, start_time=time(9, 0), end_time=time(19, 0)
        )
    return room


@pytest.fixture
def room_b(org):
    """Room B: no rules → always available."""
    return Resource.objects.create(org=org, name="Room B")


def ist_slot(days_ahead: int, hour: int, minute: int = 0):
    """A UTC-aware datetime for `days_ahead` days at hour:minute IST."""
    local = datetime.combine(
        dj_timezone.localdate() + timedelta(days=days_ahead), time(hour, minute)
    )
    return local.replace(tzinfo=IST).astimezone(UTC)


def days_until(weekday: int) -> int:
    """Days until the next given weekday (0=Mon..6=Sun), strictly future."""
    offset = (weekday - dj_timezone.localdate().weekday()) % 7
    return offset or 7
