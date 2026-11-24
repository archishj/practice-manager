"""Status transitions, reschedule, audit + event publishing (plan §1 rules)."""

from __future__ import annotations

from datetime import datetime

import pytest

from audit.models import Action, AuditLog
from core import events
from scheduling.models import AppointmentResource
from scheduling.tests.conftest import ist_slot


def _book(api, client, start_at, duration=50):
    payload = {
        "client_id": client.id,
        "mode": "OFFLINE",
        "start_at": start_at.isoformat(),
        "duration_min": duration,
    }
    resp = api.post("/api/appointments/", payload, format="json")
    assert resp.status_code == 201
    return resp.json()


@pytest.mark.django_db
def test_confirm_then_complete_is_audited(practitioner, make_client):
    api, _ = practitioner
    appointment = _book(api, make_client("Flow"), ist_slot(7, 10, 0))

    confirmed = api.post(f"/api/appointments/{appointment['id']}/confirm/").json()
    assert confirmed["status"] == "CONFIRMED"
    completed = api.post(f"/api/appointments/{appointment['id']}/complete/").json()
    assert completed["status"] == "COMPLETED"

    actions = set(
        AuditLog.objects.filter(
            entity_id=str(appointment["id"]), entity_type="appointment"
        ).values_list("action", flat=True)
    )
    assert Action.APPOINTMENT_CONFIRMED in actions
    assert Action.APPOINTMENT_COMPLETED in actions


@pytest.mark.django_db
def test_cancel_records_reason_and_publishes_event(practitioner, make_client, room_b):
    api, _ = practitioner
    appointment = _book(api, make_client("Cancel"), ist_slot(7, 11, 0))
    api.post(
        f"/api/appointments/{appointment['id']}/room/", {"room_id": room_b.id}, format="json"
    )

    seen: list[dict] = []
    events.subscribe("appointment.canceled", lambda payload: seen.append(payload))
    try:
        resp = api.post(
            f"/api/appointments/{appointment['id']}/cancel/",
            {"reason": "Client unwell"},
            format="json",
        )
    finally:
        events.reset_for_tests()

    body = resp.json()
    assert body["status"] == "CANCELED"
    assert body["cancel_reason"] == "Client unwell"
    assert seen and seen[0]["appointment_id"] == appointment["id"]
    # the room freed with the cancellation
    assert body["room"] is None

    # terminal: no further transitions
    assert api.post(f"/api/appointments/{appointment['id']}/confirm/").status_code == 409
    assert api.post(f"/api/appointments/{appointment['id']}/complete/").status_code == 409


@pytest.mark.django_db
def test_no_show_from_scheduled(practitioner, make_client):
    api, _ = practitioner
    appointment = _book(api, make_client("Ghost"), ist_slot(7, 12, 0))
    body = api.post(f"/api/appointments/{appointment['id']}/no-show/").json()
    assert body["status"] == "NO_SHOW"


@pytest.mark.django_db
def test_reschedule_moves_times_and_keeps_the_room(practitioner, make_client, room_b):
    api, _ = practitioner
    appointment = _book(api, make_client("Move"), ist_slot(7, 15, 0))
    api.post(
        f"/api/appointments/{appointment['id']}/room/", {"room_id": room_b.id}, format="json"
    )

    new_slot = ist_slot(8, 16, 0)
    resp = api.patch(
        f"/api/appointments/{appointment['id']}/",
        {"start_at": new_slot.isoformat(), "duration_min": 60},
        format="json",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert datetime.fromisoformat(body["start_at"]) == new_slot
    assert body["room"]["name"] == "Room B"
    assert body["version"] == 1  # bumped by the reschedule

    assert AuditLog.objects.filter(action=Action.APPOINTMENT_RESCHEDULED).exists()

    # a completed session cannot be moved
    api.post(f"/api/appointments/{appointment['id']}/complete/")
    resp = api.patch(f"/api/appointments/{appointment['id']}/", {"duration_min": 30}, format="json")
    assert resp.status_code == 409


@pytest.mark.django_db
def test_completed_publishes_event(practitioner, make_client):
    api, _ = practitioner
    appointment = _book(api, make_client("Done"), ist_slot(7, 9, 0))

    seen: list[dict] = []
    events.subscribe("appointment.completed", lambda payload: seen.append(payload))
    try:
        api.post(f"/api/appointments/{appointment['id']}/complete/")
    finally:
        events.reset_for_tests()
    assert seen and seen[0]["appointment_id"] == appointment["id"]


@pytest.mark.django_db
def test_mode_switch_in_person_online_and_back(practitioner, make_client, room_b):
    """Changing delivery mode is a first-class action (owner request, Phase 3):
    going online frees the booked room; coming back offline → roomPending."""
    api, _ = practitioner
    appointment = _book(api, make_client("Switch"), ist_slot(7, 15, 0))
    api.post(
        f"/api/appointments/{appointment['id']}/room/", {"room_id": room_b.id}, format="json"
    )

    # in person → online: the room frees automatically, same appointment row
    resp = api.patch(
        f"/api/appointments/{appointment['id']}/",
        {"mode": "ONLINE", "meeting_url": "https://meet.example/switched"},
        format="json",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "ONLINE"
    assert body["meeting_url"] == "https://meet.example/switched"
    assert body["room"] is None
    assert body["room_pending"] is False
    assert not AppointmentResource.objects.filter(
        appointment_id=appointment["id"], is_active=True
    ).exists()
    assert AuditLog.objects.filter(action=Action.APPOINTMENT_RESCHEDULED).exists()

    # online → back in person: roomPending again (room is re-booked manually)
    resp = api.patch(
        f"/api/appointments/{appointment['id']}/", {"mode": "OFFLINE"}, format="json"
    )
    assert resp.status_code == 200
    assert resp.json()["room_pending"] is True

    # terminal appointments can't switch mode
    api.post(f"/api/appointments/{appointment['id']}/complete/")
    resp = api.patch(
        f"/api/appointments/{appointment['id']}/", {"mode": "ONLINE"}, format="json"
    )
    assert resp.status_code == 409


@pytest.mark.django_db
def test_front_desk_can_book_but_billing_cannot(frontdesk, billing, make_client):
    fd_api, _ = frontdesk
    resp = fd_api.post(
        "/api/appointments/",
        {
            "client_id": make_client("FrontDesk").id,
            "mode": "OFFLINE",
            "start_at": ist_slot(12, 10, 0).isoformat(),
            "duration_min": 50,
        },
        format="json",
    )
    assert resp.status_code == 201

    bill_api, _ = billing
    resp = bill_api.post(
        "/api/appointments/",
        {
            "client_id": make_client("Blocked").id,
            "mode": "OFFLINE",
            "start_at": ist_slot(12, 11, 0).isoformat(),
            "duration_min": 50,
        },
        format="json",
    )
    assert resp.status_code == 403
