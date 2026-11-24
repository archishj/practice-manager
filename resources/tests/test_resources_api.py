"""Resources API: rooms CRUD + availability rules."""

from __future__ import annotations

import pytest


@pytest.mark.django_db
def test_practitioner_creates_rooms_and_rules(practitioner):
    api, _ = practitioner

    resp = api.post("/api/resources/", {"type": "ROOM", "name": "Quiet Room"}, format="json")
    assert resp.status_code == 201
    room_id = resp.json()["id"]

    resp = api.get("/api/resources/?type=ROOM")
    assert resp.status_code == 200
    assert any(r["name"] == "Quiet Room" for r in resp.json())

    resp = api.post(
        f"/api/resources/{room_id}/rules/",
        {
            "kind": "WINDOW",
            "weekday": 0,
            "start_time": "09:00",
            "end_time": "17:00",
        },
        format="json",
    )
    assert resp.status_code == 201

    # blackouts must carry a note (you'll want to know why, later)
    resp = api.post(
        f"/api/resources/{room_id}/rules/",
        {"kind": "BLACKOUT", "weekday": 0, "start_time": "09:00", "end_time": "10:00"},
        format="json",
    )
    assert resp.status_code == 400
    assert "note" in str(resp.json())

    # deleting a rule works
    rule_id = api.get(f"/api/resources/{room_id}/rules/").json()[0]["id"]
    assert api.delete(f"/api/resources/{room_id}/rules/{rule_id}/").status_code == 204


@pytest.mark.django_db
def test_front_desk_reads_but_cannot_configure(frontdesk):
    api, _ = frontdesk
    assert api.get("/api/resources/").status_code == 200
    resp = api.post("/api/resources/", {"type": "ROOM", "name": "Nope"}, format="json")
    assert resp.status_code == 403
