"""Phase 3.5 gates: tokens at rest are ciphertext; pushes never break
bookings; the mirror keeps Google in step."""

from __future__ import annotations

import pytest
from django.test import override_settings

from core.crypto_fields import decrypt_value, encrypt_value
from google_sync import calendar_api
from google_sync.services import build_event_body, push_appointment
from scheduling.models import SessionMode

# ---- encryption seam (tokens at rest) ------------------------------------- #


def test_value_encryption_roundtrip():
    ciphertext, ref = encrypt_value("fake-refresh-token")
    assert ciphertext != b"fake-refresh-token"
    assert b"fake-refresh-token" not in ciphertext
    assert decrypt_value(ciphertext, ref) == "fake-refresh-token"


def test_connection_tokens_are_ciphertext(connection):
    assert b"fake-refresh-token" not in bytes(connection.refresh_token_ct)
    assert connection.refresh_token == "fake-refresh-token"
    # access token is cached → no network on read
    assert connection.get_access_token() == "fake-access-token"


def test_access_token_refreshes_when_expired(connection, monkeypatch):
    from django.utils import timezone as dj_timezone

    monkeypatch.setattr(
        "google_sync.oauth.refresh_access_token",
        lambda refresh_token: ("fresh-access", 3600),
    )
    connection.access_token_expires_at = dj_timezone.now()
    connection.save()
    assert connection.get_access_token() == "fresh-access"


# ---- event body (what Google sees) ---------------------------------------- #


@pytest.mark.django_db
def test_event_body_shapes(appointment, connection):
    appt, _, _ = appointment

    body = build_event_body(appt, use_initials=False)
    assert body["summary"].startswith("Sync")
    assert body["start"]["dateTime"] == appt.start_at.isoformat()
    assert "location" not in body  # roomPending → no location yet

    # initials mode (the DPDP-friendly option)
    body = build_event_body(appt, use_initials=True)
    assert body["summary"].startswith("S.")

    # online session → meeting link in the description
    appt.mode = SessionMode.ONLINE
    appt.meeting_url = "https://meet.example/xyz"
    body = build_event_body(appt, use_initials=False)
    assert "meet.example/xyz" in body.get("description", "")


# ---- push engine (mocked API) --------------------------------------------- #


@pytest.mark.django_db
def test_push_inserts_then_updates(appointment, connection, monkeypatch):
    appt, _, _ = appointment
    calls = []

    def fake_insert(calendar_id, token, body):
        calls.append(("insert", calendar_id, token, body))
        return "google-event-1"

    def fake_update(calendar_id, token, event_id, body):
        calls.append(("update", event_id))
        return True

    monkeypatch.setattr(calendar_api, "insert_event", fake_insert)
    monkeypatch.setattr(calendar_api, "update_event", fake_update)

    assert push_appointment(appt.pk) is True
    appt.refresh_from_db()
    assert appt.google_event_id == "google-event-1"
    assert calls[0][0] == "insert"

    push_appointment(appt.pk)  # second push updates, never duplicates
    assert calls[1][0] == "update"


@pytest.mark.django_db
def test_push_recreates_when_google_event_vanished(appointment, connection, monkeypatch):
    appt, _, _ = appointment
    appt.google_event_id = "gone-id"
    appt.save(update_fields=["google_event_id"])

    monkeypatch.setattr(calendar_api, "update_event", lambda *a, **kw: False)
    monkeypatch.setattr(calendar_api, "insert_event", lambda *a, **kw: "new-id")

    assert push_appointment(appt.pk) is True
    appt.refresh_from_db()
    assert appt.google_event_id == "new-id"


@pytest.mark.django_db
def test_canceled_push_deletes_the_event(appointment, connection, monkeypatch):
    appt, _, _ = appointment
    deleted = []
    monkeypatch.setattr(calendar_api, "insert_event", lambda *a, **kw: "event-9")
    monkeypatch.setattr(calendar_api, "delete_event", lambda c, t, e: deleted.append(e) or True)

    push_appointment(appt.pk)
    appt.refresh_from_db()  # pick up the mirror id before mutating the instance
    from scheduling.models import AppointmentStatus
    from scheduling.services import transition_status

    transition_status(appt, AppointmentStatus.CANCELED, cancel_reason="Client unwell")
    assert push_appointment(appt.pk) is True
    appt.refresh_from_db()
    assert appt.google_event_id == ""
    assert deleted == ["event-9"]


@pytest.mark.django_db
def test_push_never_breaks_on_api_failure(appointment, connection, monkeypatch):
    appt, _, _ = appointment

    def boom(*args, **kwargs):
        raise RuntimeError("google is down")

    monkeypatch.setattr(calendar_api, "insert_event", boom)
    assert push_appointment(appt.pk) is False  # logged, swallowed


@pytest.mark.django_db
def test_push_without_connection_is_a_noop(appointment, monkeypatch):
    appt, _, _ = appointment  # no connection fixture here
    called = []
    monkeypatch.setattr(calendar_api, "insert_event", lambda *a, **kw: called.append(1))
    assert push_appointment(appt.pk) is False
    assert called == []


# ---- API surface ------------------------------------------------------------ #


@pytest.mark.django_db
def test_status_and_connect_without_configuration(practitioner):
    api, _ = practitioner
    body = api.get("/api/google/status/").json()
    assert body == {
        "configured": False,
        "connected": False,
        "email": None,
        "calendar_id": None,
        "use_initials": False,
        "last_synced_at": None,
        "calendar_url": None,
    }
    resp = api.post("/api/google/connect/", {})
    assert resp.status_code == 400
    assert "GOOGLE_CLIENT_ID" in resp.json()["detail"]


@pytest.mark.django_db
def test_connect_returns_consent_url(practitioner, monkeypatch):
    api, _ = practitioner
    with override_settings(GOOGLE_CLIENT_ID="cid", GOOGLE_CLIENT_SECRET="secret"):
        resp = api.post("/api/google/connect/", {})
        assert resp.status_code == 200
        auth_url = resp.json()["auth_url"]
        assert "accounts.google.com" in auth_url
        assert "access_type=offline" in auth_url
        assert "calendar.events" in auth_url


@pytest.mark.django_db
def test_busy_overlay_graceful_without_connection(practitioner):
    api, _ = practitioner
    resp = api.get("/api/google/busy/?start=2026-11-01T00:00:00Z&end=2026-11-08T00:00:00Z")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.django_db
def test_busy_overlay_with_connection(practitioner, connection, monkeypatch):
    api, _ = practitioner
    intervals = [{"start": "2026-11-30T09:00:00Z", "end": "2026-11-30T10:00:00Z"}]
    monkeypatch.setattr(calendar_api, "fetch_busy", lambda *a, **kw: intervals)

    resp = api.get("/api/google/busy/?start=2026-11-30T00:00:00Z&end=2026-12-01T00:00:00Z")
    assert resp.json() == intervals

    # API failure degrades to an empty overlay — never blocks booking
    def boom(*a, **kw):
        raise RuntimeError("down")

    monkeypatch.setattr(calendar_api, "fetch_busy", boom)
    resp = api.get("/api/google/busy/?start=2026-11-30T00:00:00Z&end=2026-12-01T00:00:00Z")
    assert resp.json() == []


@pytest.mark.django_db
def test_busy_overlay_accepts_encoded_utc_offsets(practitioner, connection, monkeypatch):
    """IST browsers: FullCalendar's startStr carries +05:30 and the SPA sends
    it percent-encoded (%2B). The offset must reach Google intact — this is
    the window the calendar overlay actually requests."""
    api, _ = practitioner
    seen = {}

    def fake_fetch(calendar_id, token, start, end):
        seen["start"] = start
        seen["end"] = end
        return [{"start": "2026-12-01T04:30:00Z", "end": "2026-12-01T05:30:00Z"}]

    monkeypatch.setattr(calendar_api, "fetch_busy", fake_fetch)
    resp = api.get(
        "/api/google/busy/?start=2026-11-29T00:00:00%2B05:30&end=2026-12-06T00:00:00%2B05:30"
    )
    assert resp.status_code == 200
    assert seen["start"] == "2026-11-29T00:00:00+05:30"  # offset survived
    assert resp.json()[0]["start"] == "2026-12-01T04:30:00Z"


@pytest.mark.django_db
def test_busy_overlay_rejects_unencoded_plus_window(practitioner, connection, monkeypatch):
    """The original bug: the SPA interpolated raw ISO strings into the query
    string, so a raw '+' decoded to a space server-side; Google 400'd and the
    view swallowed it into an invisible empty overlay. Now a malformed window
    is a visible 400 and Google is never called with garbage."""
    api, _ = practitioner
    called = []
    monkeypatch.setattr(calendar_api, "fetch_busy", lambda *a, **kw: called.append(1) or [])

    # a literal '+' in a query string is exactly what Django decodes as a space
    resp = api.get(
        "/api/google/busy/?start=2026-11-29T00:00:00+05:30&end=2026-12-06T00:00:00+05:30"
    )
    assert resp.status_code == 400
    assert called == []  # never forwarded to Google
