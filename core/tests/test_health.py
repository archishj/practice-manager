"""Health endpoint — the container/uptime check."""

import pytest
from django.test import Client


@pytest.mark.django_db
def test_health_reports_ok():
    resp = Client().get("/api/health/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["db"] == "ok"
    assert data["version"]


def test_health_requires_no_auth(client):
    # Plain Django view (no DRF auth machinery) — must answer anonymously.
    resp = client.get("/api/health/")
    assert resp.status_code in (200, 503)
    assert resp["Content-Type"].startswith("application/json")
