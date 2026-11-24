"""Conflict gates (plan §4 Phase 3): double-booking is impossible — at the API
(friendly 409s) AND at the database (race-safe constraints)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from scheduling.conflicts import SchedulingConflict
from scheduling.models import Appointment, SessionMode
from scheduling.services import create_appointment
from scheduling.tests.conftest import ist_slot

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
def test_same_practitioner_overlap_is_a_friendly_409(practitioner, make_client):
    api, _ = practitioner
    one, two = make_client("One"), make_client("Two")
    slot = ist_slot(7, 15, 0)

    assert _book(api, one, slot).status_code == 201
    resp = _book(api, two, ist_slot(7, 15, 30))
    assert resp.status_code == 409
    assert "Conflicts with" in resp.json()["detail"]


@pytest.mark.django_db
def test_buffer_blocks_back_to_back(practitioner, make_client):
    """A 15:00–15:50 session (10-min cleanup buffer) blocks 15:55 but not 16:05."""
    api, _ = practitioner
    one, two = make_client("One"), make_client("Two")

    assert _book(api, one, ist_slot(7, 15, 0)).status_code == 201
    assert _book(api, two, ist_slot(7, 15, 55)).status_code == 409
    assert _book(api, two, ist_slot(7, 16, 5)).status_code == 201


@pytest.mark.django_db
def test_two_practitioners_can_overlap_but_not_share_a_room(practitioner, make_client, org, room_b):
    api, user = practitioner
    other = User.objects.create_user(username="doc2")
    one, two = make_client("One"), make_client("Two")
    slot = ist_slot(8, 15, 0)

    create_appointment(
        org=org, client=one, practitioner=user, mode=SessionMode.OFFLINE.value,
        start_at=slot, duration_min=50, room=room_b,
    )
    with pytest.raises(SchedulingConflict):
        create_appointment(
            org=org, client=two, practitioner=other, mode=SessionMode.OFFLINE.value,
            start_at=slot, duration_min=50, room=room_b,
        )


@pytest.mark.django_db
def test_online_sessions_conflict_only_on_the_practitioner(practitioner, make_client):
    api, user = practitioner
    one, two = make_client("One"), make_client("Two")
    slot = ist_slot(9, 15, 0)

    # two different practitioners, both online, same time → fine
    resp = _book(api, one, slot, mode="ONLINE", practitioner_id=user.id)
    assert resp.status_code == 201
    # same practitioner, same time, online → still a conflict
    assert _book(api, two, slot, mode="ONLINE").status_code == 409


@pytest.mark.django_db
def test_database_constraint_rejects_the_race(practitioner, make_client, org):
    """Bypassing the API pre-check entirely: the constraint still wins."""
    _, user = practitioner
    client_obj = make_client("Race")
    slot = ist_slot(10, 15, 0)

    Appointment.objects.create(
        org=org, client=client_obj, practitioner=user, mode=SessionMode.OFFLINE,
        start_at=slot, end_at=slot + timedelta(minutes=50), duration_min=50,
    )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Appointment.objects.create(
                org=org, client=make_client("Race2"), practitioner=user,
                mode=SessionMode.OFFLINE, start_at=ist_slot(10, 15, 30),
                end_at=ist_slot(10, 15, 30) + timedelta(minutes=30), duration_min=30,
            )


@pytest.mark.django_db
def test_canceled_sessions_free_their_slot_and_room(practitioner, make_client, room_b):
    api, _ = practitioner
    one, two = make_client("One"), make_client("Two")
    slot = ist_slot(11, 15, 0)

    first = _book(api, one, slot, room_id=room_b.id)
    assert first.status_code == 201
    cancel = api.post(
        f"/api/appointments/{first.json()['id']}/cancel/",
        {"reason": "Client unwell"},
        format="json",
    )
    assert cancel.status_code == 200

    # both the practitioner slot and the room are free again
    assert _book(api, two, slot, room_id=room_b.id).status_code == 201
