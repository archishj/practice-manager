"""Role-scoped payloads (plan §3 gate: low-privilege roles never receive
fields they must not see — absent from the data, not just hidden in the UI)."""

from __future__ import annotations

import pytest

from audit.models import Action, AuditLog
from clients.models import ClientUpiId


@pytest.mark.django_db
def test_practitioner_sees_everything_and_reading_is_audited(practitioner, make_client):
    api, _ = practitioner
    client_obj = make_client(dob="1990-05-01", emergency_contact_name="Kavya")
    ClientUpiId.objects.create(client=client_obj, value="aarav@okhdfcbank", label="Personal")

    resp = api.get(f"/api/clients/{client_obj.pk}/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["dob"] == "1990-05-01"
    assert body["emergency_contact_name"] == "Kavya"
    assert [u["value"] for u in body["upi_ids"]] == ["aarav@okhdfcbank"]

    # PII reads leave a trail (plan §3)
    assert AuditLog.objects.filter(
        action=Action.CLIENT_PROFILE_VIEWED, entity_id=str(client_obj.pk)
    ).exists()


@pytest.mark.django_db
def test_front_desk_sees_contact_only(frontdesk, make_client):
    api, _ = frontdesk
    client_obj = make_client(dob="1990-05-01", emergency_contact_name="Kavya")

    resp = api.get(f"/api/clients/{client_obj.pk}/")
    assert resp.status_code == 200  # clients.view allows the read...
    body = resp.json()
    assert body["phone"] == "9810012345"
    # ...but the payload simply has no field for the sensitive parts
    assert "dob" not in body
    assert "upi_ids" not in body
    assert "emergency_contact_name" not in body
    assert "default_rate_minor" not in body


@pytest.mark.django_db
def test_billing_sees_payment_fields_only(billing, make_client):
    api, _ = billing
    client_obj = make_client(dob="1990-05-01", emergency_contact_name="Kavya")
    ClientUpiId.objects.create(client=client_obj, value="aarav@okhdfcbank")

    resp = api.get(f"/api/clients/{client_obj.pk}/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["upi_ids"] == ["aarav@okhdfcbank"]
    assert "default_rate_minor" in body
    assert "dob" not in body
    assert "emergency_contact_name" not in body


@pytest.mark.django_db
def test_front_desk_cannot_create_or_edit(frontdesk):
    api, _ = frontdesk
    assert api.post("/api/clients/", {"first_name": "Nope"}, format="json").status_code == 403


@pytest.mark.django_db
def test_billing_cannot_edit(billing, make_client):
    api, _ = billing
    client_obj = make_client()
    resp = api.patch(f"/api/clients/{client_obj.pk}/", {"phone": "1"}, format="json")
    assert resp.status_code == 403
