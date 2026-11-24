"""Session timeout policy (plan §3: ~20 min idle, ~12 h absolute)."""

from __future__ import annotations

import time

import pytest
from django.conf import settings


@pytest.mark.django_db
def test_idle_timeout_expires_the_session(verified_client):
    client, _ = verified_client("sleepy")
    assert client.get("/api/auth/me/").status_code == 200

    # Simulate 21 minutes of inactivity
    session = client.session
    session["last_activity"] = time.time() - (settings.SESSION_IDLE_TIMEOUT + 60)
    session.save()

    resp = client.get("/api/auth/me/")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Session expired."


@pytest.mark.django_db
def test_absolute_timeout_expires_the_session(verified_client):
    client, _ = verified_client("longtimer")
    assert client.get("/api/auth/me/").status_code == 200

    # Simulate a session issued over 12 hours ago
    session = client.session
    session["issued_at"] = time.time() - (settings.SESSION_ABSOLUTE_TIMEOUT + 60)
    session.save()

    assert client.get("/api/auth/me/").status_code == 401


@pytest.mark.django_db
def test_active_session_is_not_expired(verified_client):
    client, _ = verified_client("fresh")
    assert client.get("/api/auth/me/").status_code == 200
