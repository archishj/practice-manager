"""Private document handling (plan §3 gates): UUID names on disk, downloads
only through authenticated + audited views, no static URL can reach a file."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from audit.models import Action, AuditLog
from clients.models import ClientDocument


@pytest.mark.django_db
def test_upload_download_and_audit(practitioner, make_client, media_root):
    api, _ = practitioner
    client_obj = make_client()

    upload = SimpleUploadedFile(
        "consent-form.pdf", b"%PDF-1.4 fake-bytes", content_type="application/pdf"
    )
    resp = api.post(
        f"/api/clients/{client_obj.pk}/documents/",
        {"file": upload, "kind": "CONSENT"},
        format="multipart",
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["original_filename"] == "consent-form.pdf"
    assert body["kind"] == "CONSENT"

    document = ClientDocument.objects.get(pk=body["id"])
    # the real filename never touches disk; the file lands under the private root
    assert "consent" not in Path(document.file.name).name
    assert document.file.path.startswith(str(media_root))
    assert AuditLog.objects.filter(action=Action.DOC_UPLOADED).exists()

    # download streams through Django, forced as an attachment
    resp = api.get(f"/api/clients/{client_obj.pk}/documents/{document.pk}/download/")
    assert resp.status_code == 200
    assert b"fake-bytes" in b"".join(resp.streaming_content)
    assert "attachment" in resp["Content-Disposition"]

    # every download leaves an audit row with the requester's IP
    entry = AuditLog.objects.filter(action=Action.DOC_VIEWED).first()
    assert entry is not None
    assert entry.ip is not None


@pytest.mark.django_db
def test_documents_are_not_reachable_via_static_paths(practitioner, make_client, media_root):
    api, _ = practitioner
    client_obj = make_client()
    upload = SimpleUploadedFile("x.pdf", b"pdf", content_type="application/pdf")
    resp = api.post(
        f"/api/clients/{client_obj.pk}/documents/", {"file": upload}, format="multipart"
    )
    assert resp.status_code == 201
    stored = ClientDocument.objects.get(pk=resp.json()["id"]).file.name

    # guessing the on-disk path through any public route 404s (spa fallback
    # refuses file-like paths; media_private/ has no route at all)
    assert api.get(f"/media_private/{stored}").status_code == 404
    assert api.get(f"/{stored}").status_code == 404
    assert api.get("/static/media_private/anything.pdf").status_code == 404


@pytest.mark.django_db
def test_markup_uploads_are_rejected(practitioner, make_client):
    api, _ = practitioner
    client_obj = make_client()
    upload = SimpleUploadedFile("evil.html", b"<script>alert(1)</script>", content_type="text/html")
    resp = api.post(
        f"/api/clients/{client_obj.pk}/documents/", {"file": upload}, format="multipart"
    )
    assert resp.status_code == 400


@pytest.mark.django_db
def test_front_desk_cannot_access_documents(frontdesk, make_client):
    api, _ = frontdesk
    client_obj = make_client()
    assert api.get(f"/api/clients/{client_obj.pk}/documents/").status_code == 403
