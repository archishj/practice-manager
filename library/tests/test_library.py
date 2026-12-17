"""Library gates: folder CRUD with the non-empty delete guard, PDF upload +
inline streaming through the authenticated view, link items, moves between
folders, and the role matrix (practitioner/owner in; front desk out)."""

from __future__ import annotations

from django.core.files.uploadedfile import SimpleUploadedFile

FOLDERS = "/api/library/folders/"
ITEMS = "/api/library/items/"
UPLOAD = "/api/library/items/upload/"


def make_folder(api, name):
    resp = api.post(FOLDERS, {"name": name}, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()


def make_link(api, folder_id, title="Progressive relaxation", url="https://example.com/video"):
    resp = api.post(
        ITEMS,
        {"folder_id": folder_id, "title": title, "url": url},
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()


def upload_pdf(api, folder_id, pdf, title="Anxiety worksheet"):
    resp = api.post(
        UPLOAD,
        {"folder_id": folder_id, "title": title, "file": pdf},
        format="multipart",
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()


def test_folder_crud_and_duplicate_names(owner, db):
    api, _ = owner
    folder = make_folder(api, "Anxiety tools")
    assert folder["item_count"] == 0

    # duplicate names are refused (case-insensitive) — folders stay unambiguous
    dup = api.post(FOLDERS, {"name": "anxiety tools"}, format="json")
    assert dup.status_code == 400

    renamed = api.patch(f"{FOLDERS}{folder['id']}/", {"name": "Anxiety toolkit"}, format="json")
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Anxiety toolkit"

    assert api.delete(f"{FOLDERS}{folder['id']}/").status_code == 204


def test_folder_delete_guard_requires_empty(owner, db):
    api, _ = owner
    folder = make_folder(api, "Worksheets")
    make_link(api, folder["id"])

    refused = api.delete(f"{FOLDERS}{folder['id']}/")
    assert refused.status_code == 400
    assert "still has items" in refused.json()["detail"]

    # empty it, then delete works
    item_id = api.get(f"{ITEMS}?folder_id={folder['id']}").json()[0]["id"]
    assert api.delete(f"{ITEMS}{item_id}/").status_code == 204
    assert api.delete(f"{FOLDERS}{folder['id']}/").status_code == 204


def test_pdf_upload_and_inline_streaming(owner, make_pdf, db):
    api, _ = owner
    folder = make_folder(api, "Handouts")
    item = upload_pdf(api, folder["id"], make_pdf())

    assert item["kind"] == "PDF"
    assert item["original_filename"] == "handout.pdf"
    assert item["size"] > 0

    # streamed through the authenticated view — inline, not a download slam
    resp = api.get(f"{ITEMS}{item['id']}/file/")
    assert resp.status_code == 200
    assert "inline" in resp["Content-Disposition"]
    assert "attachment" not in resp["Content-Disposition"]
    streamed = b"".join(resp.streaming_content)
    assert streamed[:8].startswith(b"%PDF-")


def test_only_pdfs_are_accepted(owner, make_pdf, db):
    api, _ = owner
    folder = make_folder(api, "Handouts")

    markup = SimpleUploadedFile("evil.html", b"<script>x</script>", content_type="text/html")
    refused = api.post(
        UPLOAD, {"folder_id": folder["id"], "title": "Nope", "file": markup}, format="multipart"
    )
    assert refused.status_code == 400
    assert "Only PDF" in str(refused.json())


def test_link_items_require_urls_and_open_externally(owner, db):
    api, _ = owner
    folder = make_folder(api, "Training videos")

    missing = api.post(
        ITEMS, {"folder_id": folder["id"], "title": "No URL"}, format="json"
    )
    assert missing.status_code == 400

    item = make_link(api, folder["id"])
    assert item["kind"] == "LINK"
    assert item["url"].startswith("https://")
    # link items have no file to stream
    assert api.get(f"{ITEMS}{item['id']}/file/").status_code == 400


def test_items_move_between_folders(owner, db):
    api, _ = owner
    source = make_folder(api, "Inbox")
    target = make_folder(api, "Anxiety tools")
    item = make_link(api, source["id"])

    moved = api.patch(f"{ITEMS}{item['id']}/", {"folder_id": target["id"]}, format="json")
    assert moved.status_code == 200
    assert moved.json()["folder_id"] == target["id"]
    assert moved.json()["folder_name"] == "Anxiety tools"


def test_role_gates(owner, practitioner, frontdesk, make_pdf, db):
    api_owner, user = owner
    api_doc, _ = practitioner
    api_front, _ = frontdesk

    # practitioners share the library lane; front desk never sees it
    assert api_doc.get(FOLDERS).status_code == 200
    folder = make_folder(api_doc, "Shared tools")
    made = api_doc.post(
        ITEMS,
        {"folder_id": folder["id"], "title": "Doc link", "url": "https://example.com"},
        format="json",
    )
    assert made.status_code == 201

    assert api_front.get(FOLDERS).status_code == 403
    assert api_front.get(ITEMS).status_code == 403
    assert api_front.post(FOLDERS, {"name": "Nope"}, format="json").status_code == 403

    # and the streamed file is gated the same way
    pdf_item = upload_pdf(api_owner, folder["id"], make_pdf())
    assert api_front.get(f"{ITEMS}{pdf_item['id']}/file/").status_code == 403
    assert api_doc.get(f"{ITEMS}{pdf_item['id']}/file/").status_code == 200
