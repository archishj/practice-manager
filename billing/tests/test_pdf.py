"""The "PDF renders" gate (plan §4 Phase 5).

WeasyPrint ships in requirements/prod.txt (the Docker image installs its
pango/cairo system libs); CI installs it as an explicit step. On hosts
without those libs the test skips rather than fails — the gate still runs
everywhere the prod dependencies do.
"""

from __future__ import annotations

import pytest


def test_issued_invoice_pdf_renders(owner, make_client, make_session):
    pytest.importorskip("weasyprint", reason="prod-only dependency (Docker image / CI)")
    api, user = owner
    client = make_client()
    session = make_session(user, client)
    created = api.post(
        "/api/billing/invoices/",
        {"client_id": client.pk, "items": [{"kind": "SESSION", "appointment_id": session.pk}]},
        format="json",
    )
    assert created.status_code == 201
    invoice = created.json()

    resp = api.get(f"/api/billing/invoices/{invoice['id']}/pdf/")
    assert resp.status_code == 200
    assert resp["Content-Type"] == "application/pdf"
    assert bytes(resp.content[:5]) == b"%PDF-"
    assert "attachment" in resp["Content-Disposition"]


def test_draft_pdf_is_watermarked_as_draft(owner, make_client, make_session):
    pytest.importorskip("weasyprint", reason="prod-only dependency (Docker image / CI)")
    api, user = owner
    client = make_client()
    session = make_session(user, client)
    created = api.post(
        "/api/billing/invoices/",
        {"client_id": client.pk, "items": [{"kind": "SESSION", "appointment_id": session.pk}]},
        format="json",
    )
    resp = api.get(f"/api/billing/invoices/{created.json()['id']}/pdf/")
    assert resp.status_code == 200
    assert b"DRAFT" in resp.content  # the draft stamp is right in the bytes
