"""Room booking (the roomPending flow) + availability windows/blackouts."""

from __future__ import annotations

from datetime import time, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone as dj_timezone

from resources.models import AvailabilityRule, RuleKind
from scheduling.tests.conftest import days_until, ist_slot

User = get_user_model()


def _book(api, client, start_at, duration=50, mode="OFFLINE", room_id=None, practitioner_id=None):
    payload = {
        "client_id": client.id,
        "mode": mode,
        "start_at": start_at.isoformat(),
        "duration_min": duration,
    }
    if room_id is not None:
        payload["room_id"] = room_id
    if practitioner_id is not None:
        payload["practitioner_id"] = practitioner_id
    return api.post("/api/appointments/", payload, format="json")


@pytest.mark.django_db
def test_room_pending_flow(practitioner, make_client, room_b):
    api, _ = practitioner
    client_obj = make_client("Pending")
    resp = _book(api, client_obj, ist_slot(7, 15, 0))
    assert resp.status_code == 201
    appointment = resp.json()
    assert appointment["room_pending"] is True
    assert appointment["room"] is None

    # assign the room later — the calendar marking that it's booked
    resp = api.post(
        f"/api/appointments/{appointment['id']}/room/",
        {"room_id": room_b.id},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.json()["room"]["name"] == "Room B"
    assert resp.json()["room_pending"] is False

    # and unassign → back to pending
    resp = api.post(
        f"/api/appointments/{appointment['id']}/room/",
        {"room_id": None},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.json()["room_pending"] is True


@pytest.mark.django_db
def test_assigning_a_taken_room_conflicts(practitioner, make_client, room_b):
    api, _ = practitioner
    other = User.objects.create_user(username="doc2")
    one, two = make_client("One"), make_client("Two")
    slot = ist_slot(8, 15, 0)

    first = _book(api, one, slot, room_id=room_b.id)
    assert first.status_code == 201

    # a second session with a DIFFERENT practitioner, no room yet;
    # assigning Room B later → 409
    second = _book(api, two, slot, practitioner_id=other.id)
    assert second.status_code == 201
    resp = api.post(
        f"/api/appointments/{second.json()['id']}/room/",
        {"room_id": room_b.id},
        format="json",
    )
    assert resp.status_code == 409


@pytest.mark.django_db
def test_online_sessions_cannot_book_rooms(practitioner, make_client, room_b):
    api, _ = practitioner
    client_obj = make_client("Online")
    resp = _book(api, client_obj, ist_slot(9, 15, 0), mode="ONLINE", room_id=room_b.id)
    assert resp.status_code == 409


@pytest.mark.django_db
def test_blackout_rejects(practitioner, make_client, room_b):
    api, _ = practitioner
    client_obj = make_client("Blocked")
    blackout_day = dj_timezone.localdate() + timedelta(days=5)

    AvailabilityRule.objects.create(
        resource=room_b,
        kind=RuleKind.BLACKOUT,
        start_time=time(0, 0),
        end_time=time(23, 59),
        valid_from=blackout_day,
        valid_until=blackout_day,
        note="Maintenance",
    )
    resp = _book(api, client_obj, ist_slot(5, 15, 0), room_id=room_b.id)
    assert resp.status_code == 409
    assert "unavailable" in resp.json()["detail"]

    # the day after is fine
    assert _book(api, client_obj, ist_slot(6, 15, 0), room_id=room_b.id).status_code == 201


@pytest.mark.django_db
def test_configured_hours_reject_outside_windows(practitioner, make_client, room_a):
    api, _ = practitioner
    client_obj = make_client("Windowed")

    # Room A is Mon–Fri 09:00–19:00 → Saturday afternoon is rejected
    saturday = days_until(5)
    resp = _book(api, client_obj, ist_slot(saturday, 15, 0), room_id=room_a.id)
    assert resp.status_code == 409
    assert "configured hours" in resp.json()["detail"]

    # next Tuesday afternoon is fine
    tuesday = days_until(1)
    assert _book(api, client_obj, ist_slot(tuesday, 15, 0), room_id=room_a.id).status_code == 201


@pytest.mark.django_db
def test_room_needed_list_is_the_reminder(practitioner, make_client, room_b):
    api, _ = practitioner
    pending_client = make_client("Pending")
    roomed_client = make_client("Roomed")
    online_client = make_client("Online")

    resp = _book(api, pending_client, ist_slot(3, 11, 0))
    assert resp.status_code == 201
    pending_id = resp.json()["id"]

    assert _book(api, roomed_client, ist_slot(3, 13, 0), room_id=room_b.id).status_code == 201
    assert _book(api, online_client, ist_slot(3, 15, 0), mode="ONLINE").status_code == 201

    body = api.get("/api/appointments/room-needed/").json()
    assert [a["id"] for a in body] == [pending_id]


@pytest.mark.django_db
def test_billing_role_cannot_view_the_schedule(billing):
    api, _ = billing
    assert api.get("/api/appointments/").status_code == 403
