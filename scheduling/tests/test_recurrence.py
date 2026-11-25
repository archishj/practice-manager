"""Recurrence: materialization, wall-clock stability (IST + DST), fork."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone as dj_timezone

from core.models import Organization
from scheduling.models import Appointment, AppointmentStatus, SessionMode
from scheduling.services import (
    create_appointment,
    create_series,
    materialize_series,
)
from scheduling.tests.conftest import IST, ist_slot

User = get_user_model()
NY = ZoneInfo("America/New_York")


@pytest.mark.django_db
def test_weekly_series_materializes_in_ist(practitioner, make_client, org):
    api, user = practitioner
    client_obj = make_client("Weekly")

    resp = api.post(
        "/api/appointments/",
        {
            "client_id": client_obj.id,
            "mode": "ONLINE",
            "start_at": ist_slot(7, 15, 0).isoformat(),
            "duration_min": 50,
            "meeting_url": "https://meet.example/demo",
            "recurrence": {
                "byweekday": [(dj_timezone.localdate() + timedelta(days=7)).weekday()],
                "count": 26,
            },
        },
        format="json",
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["series_created"] == 26
    assert body["series_id"] is not None

    # every occurrence sits at the same wall-clock time (15:00 IST = 09:30 UTC)
    occurrences = Appointment.objects.filter(series_id=body["series_id"]).order_by("start_at")
    assert occurrences.count() == 26
    for occurrence in occurrences:
        local = occurrence.start_at.astimezone(IST)
        assert (local.hour, local.minute) == (15, 0)
        assert occurrence.mode == SessionMode.ONLINE
    # recurring sessions start without rooms (rooms are assigned per occurrence)
    assert not occurrences.first().resource_bookings.exists()

    # materializing again creates nothing (idempotent)
    assert materialize_series(occurrences.first().series) == 0


@pytest.mark.django_db
def test_series_skips_slots_already_occupied(practitioner, make_client, org):
    """Someone books the first occurrence's slot BEFORE the series exists —
    materialization must skip it quietly, not crash the whole series."""
    from datetime import timedelta

    from django.utils import timezone as dj_tz

    api, user = practitioner
    intruder = make_client("Intruder")
    weekly_client = make_client("Weekly")
    start_day = dj_tz.localdate() + timedelta(days=7)
    first_slot = ist_slot(7, 15, 0)

    create_appointment(
        org=org, client=intruder, practitioner=user,
        mode=SessionMode.OFFLINE, start_at=first_slot, duration_min=50,
    )
    resp = api.post(
        "/api/appointments/",
        {
            "client_id": weekly_client.id,
            "mode": "OFFLINE",
            "start_at": first_slot.isoformat(),
            "duration_min": 50,
            # the weekday matches the start date — no dependence on today
            "recurrence": {"byweekday": [start_day.weekday()], "count": 26},
        },
        format="json",
    )
    assert resp.status_code == 201
    series_id = resp.json()["series_id"]

    occurrences = Appointment.objects.filter(series_id=series_id).order_by("start_at")
    assert occurrences.count() == 25  # the occupied slot stays a gap
    assert not Appointment.objects.filter(series_id=series_id, start_at=first_slot).exists()


@pytest.mark.django_db
def test_until_date_bounds_the_series(practitioner, make_client, org):
    _, user = practitioner
    client_obj = make_client("Bounded")
    start_day = dj_timezone.localdate() + timedelta(days=7)
    series = create_series(
        org=org, client=client_obj, practitioner=user,
        mode=SessionMode.OFFLINE, start_at=ist_slot(7, 10, 0), duration_min=50,
        # weekday matches the start date; UNTIL allows exactly one more week
        byweekday=[start_day.weekday()],
        until_date=start_day + timedelta(days=7),
    )
    occurrences = Appointment.objects.filter(series=series).order_by("start_at")
    assert occurrences.count() == 2  # start + one more week, then UNTIL caps it


@pytest.mark.django_db
def test_wall_time_survives_dst_transitions(make_client, org):
    """The plan's DST gate — proven with a zone that HAS transitions, even
    though IST itself is fixed. 15:00 stays 15:00 across the fall-back."""
    org_ny = Organization.objects.create(
        name="NY Practice", default_timezone="America/New_York", currency="INR"
    )
    user = User.objects.create_user(username="nydoc")
    client_obj = make_client("DST")
    client_obj.org = org_ny
    client_obj.save(update_fields=["org"])

    start = datetime(2026, 10, 27, 15, 0, tzinfo=NY)  # still EDT
    series = create_series(
        org=org_ny, client=client_obj, practitioner=user,
        mode=SessionMode.ONLINE, start_at=start, duration_min=50,
        byweekday=[1], count=6,
    )
    occurrences = {
        o.start_at.astimezone(NY).date(): o for o in Appointment.objects.filter(series=series)
    }

    # before fall-back (Nov 1 2026): 15:00 EDT = 19:00 UTC
    assert occurrences[date(2026, 10, 27)].start_at.hour == 19
    # after fall-back: 15:00 EST = 20:00 UTC — same wall clock, shifted UTC
    assert occurrences[date(2026, 11, 3)].start_at.hour == 20
    assert occurrences[date(2026, 11, 3)].start_at.astimezone(NY).hour == 15


@pytest.mark.django_db
def test_fork_preserves_statuses_and_cuts_cleanly(practitioner, make_client, org):
    api, user = practitioner
    client_obj = make_client("Fork")

    resp = api.post(
        "/api/appointments/",
        {
            "client_id": client_obj.id,
            "mode": "OFFLINE",
            "start_at": ist_slot(7, 14, 0).isoformat(),
            "duration_min": 50,
            "recurrence": {
                "byweekday": [(dj_timezone.localdate() + timedelta(days=7)).weekday()],
                "count": 8,
            },
        },
        format="json",
    )
    series_id = resp.json()["series_id"]
    occurrences = list(
        Appointment.objects.filter(series_id=series_id).order_by("start_at")
    )
    assert len(occurrences) == 8

    # cancel the 3rd occurrence, then fork FROM it — "this and following"
    third = occurrences[2]
    api.post(
        f"/api/appointments/{third.id}/cancel/", {"reason": "Festival"}, format="json"
    )

    fork_resp = api.post(f"/api/appointments/{third.id}/series/fork/")
    assert fork_resp.status_code == 200
    new_series_id = fork_resp.json()["new_series_id"]

    assert Appointment.objects.filter(series_id=series_id).count() == 2  # old keeps 1st, 2nd
    new_occurrences = list(
        Appointment.objects.filter(series_id=new_series_id).order_by("start_at")
    )
    assert len(new_occurrences) == 6  # 3rd..8th moved

    # the canceled occurrence stays canceled in the fork — no resurrections
    forked_third = new_occurrences[0]
    assert forked_third.status == AppointmentStatus.CANCELED
    assert forked_third.cancel_reason == "Festival"
    assert all(o.status == AppointmentStatus.SCHEDULED for o in new_occurrences[1:])


@pytest.mark.django_db
def test_fork_requires_a_series(practitioner, make_client):
    api, _ = practitioner
    resp = api.post(
        "/api/appointments/",
        {
            "client_id": make_client("OneOff").id,
            "mode": "OFFLINE",
            "start_at": ist_slot(9, 10, 0).isoformat(),
            "duration_min": 50,
        },
        format="json",
    )
    appointment_id = resp.json()["id"]
    assert api.post(f"/api/appointments/{appointment_id}/series/fork/").status_code == 409
