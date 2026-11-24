"""Login + MFA flow (plan §3 gate: 'MFA required on login')."""

from __future__ import annotations

import time

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from accounts.tests.test_totp import totp
from audit.models import Action, AuditLog


@pytest.mark.django_db
def test_failed_login_is_rejected_and_audited():
    User = get_user_model()
    User.objects.create_user(username="alice", password="pw-12345678")

    client = APIClient()
    resp = client.post(
        "/api/auth/login/", {"username": "alice", "password": "wrong"}, format="json"
    )

    assert resp.status_code == 401
    assert AuditLog.objects.filter(action=Action.USER_LOGIN_FAILED, entity_id="alice").exists()


@pytest.mark.django_db
def test_first_login_enrolls_totp_then_unlocks_the_api():
    # The very first real login in this app is the owner's — model that here.
    User = get_user_model()
    User.objects.create_user(username="alice", password="pw-12345678", is_superuser=True)
    client = APIClient()

    # 1) password step -> enrollment materials, NOT an unlocked session
    resp = client.post(
        "/api/auth/login/", {"username": "alice", "password": "pw-12345678"}, format="json"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["enrollment_required"] is True
    assert "otpauth://totp/" in body["otpauth_url"]
    secret = body["secret"]
    assert AuditLog.objects.filter(action=Action.USER_LOGIN_SUCCESS, entity_id="alice").exists()

    # 2) authenticated-but-unverified: every non-auth API call is gated
    assert client.get("/api/staff/").status_code == 403

    # 3) the current token confirms the device and unlocks the session.
    #    (Wrong-token behavior lives in its own test: django-otp throttles a
    #    device after a failed attempt, so a success immediately after a
    #    failure would be unfairly throttled here too.)
    resp = client.post("/api/auth/mfa/verify/", {"token": totp(secret)}, format="json")
    assert resp.status_code == 200
    assert resp.json()["verified"] is True
    assert AuditLog.objects.filter(action=Action.MFA_ENROLLED).exists()

    # 4) MFA-verified + OWNER -> the gate opens
    assert client.get("/api/staff/").status_code == 200


@pytest.mark.django_db
def test_wrong_totp_token_is_rejected_and_audited():
    User = get_user_model()
    User.objects.create_user(username="mallory", password="pw-12345678")
    client = APIClient()

    resp = client.post(
        "/api/auth/login/", {"username": "mallory", "password": "pw-12345678"}, format="json"
    )
    assert resp.status_code == 200
    secret = resp.json()["secret"]

    # a token from ~5 minutes in the future is outside the accepted drift window
    future_token = totp(secret, at=time.time() + 300)
    resp = client.post("/api/auth/mfa/verify/", {"token": future_token}, format="json")
    assert resp.status_code == 403
    assert AuditLog.objects.filter(action=Action.MFA_VERIFY_FAILED).exists()
    assert client.get("/api/staff/").status_code == 403  # still gated


@pytest.mark.django_db
def test_second_login_requires_the_token(verified_client):
    # First login goes through full enrollment via the fixture factory
    _, alice = verified_client("alice")

    # A fresh login for the same (now enrolled) user must hit the MFA step
    client = APIClient()
    resp = client.post(
        "/api/auth/login/", {"username": "alice", "password": "pw-12345678"}, format="json"
    )
    assert resp.status_code == 200
    assert resp.json() == {"mfa_required": True}
    assert client.get("/api/auth/me/").status_code == 200  # exempt while pending
    assert client.get("/api/staff/").status_code == 403  # gated until verified


@pytest.mark.django_db
def test_logout_is_audited(verified_client):
    client, _ = verified_client("alice")

    resp = client.post("/api/auth/logout/", {}, format="json")
    assert resp.status_code == 204

    assert AuditLog.objects.filter(action=Action.USER_LOGOUT, entity_id="alice").exists()
    # And the session is gone: the API no longer recognizes us
    assert client.get("/api/auth/me/").status_code == 403
