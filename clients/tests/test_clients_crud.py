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
        "upi_id": "meera@okhdfcbank",
        "default_currency": "INR",
        "default_rate": "1500.00",
    }
    resp = api.post("/api/clients/", payload, format="json")
    assert resp.status_code == 201
    body = resp.json()
    # rate arrives as a decimal, is stored as integer paise — never a float
    assert body["default_rate_minor"] == 150000
    assert body["default_rate"] == "1500.00"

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
        "/api/clients/", {"first_name": "X", "upi_id": "not a upi id"}, format="json"
    )
    assert resp.status_code == 400
    assert "upi_id" in resp.json()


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
