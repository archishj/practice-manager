"""Client CRUD, search, and archive flow (plan §4 Phase 2 gates)."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from audit.models import Action, AuditLog
from clients.models import Client


@pytest.mark.django_db
def test_anonymous_cannot_list_clients():
    assert APIClient().get("/api/clients/").status_code == 403


@pytest.mark.django_db
def test_practitioner_creates_and_updates_a_client(practitioner, org):
    api, _ = practitioner

    payload = {
        "first_name": "Meera",
        "last_name": "Nair",
        "phone": "9812345670",
        "upi_ids": [
            {"value": "meera@okhdfcbank", "label": "Personal"},
            {"value": "meera.work@okicici", "label": "Work"},
        ],
        "default_currency": "INR",
        "default_rate": "1500.00",
    }
    resp = api.post("/api/clients/", payload, format="json")
    assert resp.status_code == 201
    body = resp.json()
    # rate arrives as a decimal, is stored as integer paise — never a float
    assert body["default_rate_minor"] == 150000
    assert body["default_rate"] == "1500.00"
    # multiple UPI ids: a list, not a single field
    assert [u["value"] for u in body["upi_ids"]] == [
        "meera@okhdfcbank",
        "meera.work@okicici",
    ]

    client_obj = Client.objects.get(pk=body["id"])
    assert client_obj.org == org  # org came from the session, not the request
    assert AuditLog.objects.filter(
        action=Action.CLIENT_CREATED, entity_id=str(client_obj.pk)
    ).exists()

    resp = api.patch(f"/api/clients/{client_obj.pk}/", {"phone": "9999999999"}, format="json")
    assert resp.status_code == 200
    client_obj.refresh_from_db()
    assert client_obj.phone == "9999999999"
    assert AuditLog.objects.filter(action=Action.CLIENT_UPDATED).exists()


@pytest.mark.django_db
def test_upi_id_format_is_validated(practitioner):
    api, _ = practitioner
    resp = api.post(
        "/api/clients/",
        {"first_name": "X", "upi_ids": [{"value": "not a upi id"}]},
        format="json",
    )
    assert resp.status_code == 400
    assert "upi_ids" in resp.json()


@pytest.mark.django_db
def test_multiple_upi_ids_use_replace_semantics(practitioner):
    """The list is replaced wholesale on update — empty list clears all."""
    api, _ = practitioner
    resp = api.post(
        "/api/clients/",
        {
            "first_name": "Multi",
            "upi_ids": [
                {"value": "multi.home@okhdfcbank", "label": "Personal"},
                {"value": "multi.spouse@okicici", "label": "Spouse"},
            ],
        },
        format="json",
    )
    assert resp.status_code == 201
    client_id = resp.json()["id"]
    assert [u["value"] for u in resp.json()["upi_ids"]] == [
        "multi.home@okhdfcbank",
        "multi.spouse@okicici",
    ]

    resp = api.patch(
        f"/api/clients/{client_id}/", {"upi_ids": [{"value": "multi.work@oksbi"}]}, format="json"
    )
    assert [u["value"] for u in resp.json()["upi_ids"]] == ["multi.work@oksbi"]

    resp = api.patch(f"/api/clients/{client_id}/", {"upi_ids": []}, format="json")
    assert resp.json()["upi_ids"] == []


@pytest.mark.django_db
def test_search_finds_by_name_and_phone(practitioner, make_client):
    api, _ = practitioner
    make_client(first_name="Aarav", last_name="Sharma", phone="9810012345")
    make_client(first_name="Priya", last_name="Patel", phone="9820067890")

    resp = api.get("/api/clients/?q=shar")
    assert [c["last_name"] for c in resp.json()] == ["Sharma"]

    resp = api.get("/api/clients/?q=9820067890")
    assert [c["last_name"] for c in resp.json()] == ["Patel"]


@pytest.mark.django_db
def test_archive_flow(practitioner, make_client):
    api, _ = practitioner
    client_obj = make_client()

    # archived -> hidden from the default list, still reachable directly
    resp = api.post(f"/api/clients/{client_obj.pk}/archive/")
    assert resp.status_code == 200
    assert "archived_at" in resp.json()

    assert [c["id"] for c in api.get("/api/clients/").json()] == []
    assert api.get(f"/api/clients/{client_obj.pk}/").status_code == 200
    assert [
        c["id"] for c in api.get("/api/clients/?archived=only").json()
    ] == [client_obj.pk]
    assert AuditLog.objects.filter(action=Action.CLIENT_ARCHIVED).exists()

    # unarchive -> back in the active list
    assert api.post(f"/api/clients/{client_obj.pk}/unarchive/").status_code == 200
    assert [c["id"] for c in api.get("/api/clients/").json()] == [client_obj.pk]
    assert AuditLog.objects.filter(action=Action.CLIENT_UNARCHIVED).exists()

    # idempotent guards
    assert api.post(f"/api/clients/{client_obj.pk}/archive/").status_code == 200
    assert api.post(f"/api/clients/{client_obj.pk}/archive/").status_code == 400
