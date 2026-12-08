"""Phase 4 verification gates (plan §4):

- raw API response for a low-priv role contains no note field
- signed-note edit rejected (API + ORM guard + DB trigger)
- two-tab draft edit → second save 409 + reload
- addendum renders beneath the signed note
- DB dump shows ciphertext
plus the audit expectations: NOTE_VIEWED / NOTE_BREAK_GLASS_VIEWED /
NOTE_EDITED / NOTE_SIGNED land for exactly the actions that happened.
"""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from audit.models import Action, AuditLog
from notes.models import SessionNote

NOTE_PATH = "/api/appointments/{appt}/note/"
PATCH_PATH = "/api/notes/{note}/"


def audit_rows(action: str, entity_id) -> int:
    return AuditLog.objects.filter(action=action, entity_id=str(entity_id)).count()


# --------------------------------------------------------------------------- #
# Creation, reads, role/object scoping
# --------------------------------------------------------------------------- #


def test_author_create_and_read_round_trip(practitioner, make_appointment):
    api, user = practitioner
    appointment = make_appointment(user)

    created = api.post(
        NOTE_PATH.format(appt=appointment.pk),
        {"template": "FREEFORM", "content": "Client arrived on time."},
        format="json",
    )
    assert created.status_code == 201
    note = created.json()
    assert note["status"] == "DRAFT"
    assert note["author_name"] == "doctor"
    assert note["content"] == "Client arrived on time."

    fetched = api.get(NOTE_PATH.format(appt=appointment.pk)).json()
    assert fetched["content"] == "Client arrived on time."
    # the author's read is audited
    assert audit_rows(Action.NOTE_VIEWED, note["id"]) == 1


def test_second_note_for_same_appointment_conflicts(practitioner, make_appointment):
    api, user = practitioner
    appointment = make_appointment(user)
    first = api.post(NOTE_PATH.format(appt=appointment.pk), {"content": "one"}, format="json")
    assert first.status_code == 201
    second = api.post(NOTE_PATH.format(appt=appointment.pk), {"content": "two"}, format="json")
    assert second.status_code == 409


def test_frontdesk_gets_no_note_fields_at_all(frontdesk, note_id):
    api_front, _ = frontdesk
    doctor_api, doctor, note = note_id
    appt_id = note["appointment_id"]

    resp = api_front.get(NOTE_PATH.format(appt=appt_id))
    assert resp.status_code == 403  # no notes.* action for this role — denied
    # creating is equally out of bounds
    create_attempt = api_front.post(NOTE_PATH.format(appt=appt_id), {"content": "x"}, format="json")
    assert create_attempt.status_code == 403


def test_auditor_receives_metadata_only(auditor, note_id):
    api_aud, aud_user = auditor
    _, _, note = note_id

    resp = api_aud.get(NOTE_PATH.format(appt=note["appointment_id"]))
    assert resp.status_code == 200
    body = resp.json()
    # content is absent from the payload by construction, not hidden in the UI
    assert "content" not in body
    assert "addenda" not in body
    assert body["status"] == "DRAFT"
    # metadata reads are not content reads — nothing was audited for the auditor
    assert (
        AuditLog.objects.filter(
            action__in=[Action.NOTE_VIEWED, Action.NOTE_BREAK_GLASS_VIEWED],
            actor=aud_user,
            entity_id=str(note["id"]),
        ).count()
        == 0
    )


def test_non_author_practitioner_cannot_read(other_practitioner, note_id):
    api_other, _ = other_practitioner
    _, _, note = note_id
    resp = api_other.get(NOTE_PATH.format(appt=note["appointment_id"]))
    assert resp.status_code == 403


def test_owner_break_glass_read_is_audited(owner, note_id):
    api_owner, owner_user = owner
    _, _, note = note_id

    resp = api_owner.get(NOTE_PATH.format(appt=note["appointment_id"]))
    assert resp.status_code == 200
    assert resp.json()["content"] == "Client arrived on time."
    assert (
        AuditLog.objects.filter(
            action=Action.NOTE_BREAK_GLASS_VIEWED, actor=owner_user, entity_id=str(note["id"])
        ).count()
        == 1
    )


def test_missing_note_is_404(practitioner, make_appointment):
    api, user = practitioner
    appointment = make_appointment(user)
    assert api.get(NOTE_PATH.format(appt=appointment.pk)).status_code == 404


# --------------------------------------------------------------------------- #
# Drafts: optimistic versioning, edit rights
# --------------------------------------------------------------------------- #


def test_two_tab_edit_second_save_conflicts(practitioner, make_appointment):
    api, user = practitioner
    appointment = make_appointment(user)
    created = api.post(
        NOTE_PATH.format(appt=appointment.pk), {"content": "v0 text"}, format="json"
    )
    assert created.status_code == 201
    note = created.json()
    assert note["version"] == 0

    first_tab = api.patch(
        PATCH_PATH.format(note=note["id"]), {"version": 0, "content": "tab A text"}, format="json"
    )
    assert first_tab.status_code == 200
    assert first_tab.json()["version"] == 1

    second_tab = api.patch(
        PATCH_PATH.format(note=note["id"]), {"version": 0, "content": "tab B text"}, format="json"
    )
    assert second_tab.status_code == 409

    # the surviving content is the first save's
    fresh = api.get(NOTE_PATH.format(appt=appointment.pk)).json()
    assert fresh["content"] == "tab A text"
    assert audit_rows(Action.NOTE_EDITED, note["id"]) == 2  # creation + one edit


def test_non_author_cannot_edit(other_practitioner, owner, note_id):
    api_other, _ = other_practitioner
    api_owner, _ = owner
    _, _, note = note_id

    assert (
        api_other.patch(
            PATCH_PATH.format(note=note["id"]), {"version": 0, "content": "hijack"}, format="json"
        ).status_code
        == 403
    )
    # owner/admin retain break-glass authority over any draft (audited)
    owner_edit = api_owner.patch(
        PATCH_PATH.format(note=note["id"]), {"version": 0, "content": "owner edit"}, format="json"
    )
    assert owner_edit.status_code == 200


# --------------------------------------------------------------------------- #
# Signing: one-way transition, immutability (all three layers)
# --------------------------------------------------------------------------- #


def test_sign_sets_fields_and_audits(practitioner, note_id):
    api, user, note = note_id

    resp = api.post(f"/api/notes/{note['id']}/sign/", {}, format="json")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "SIGNED"
    assert body["signed_at"] is not None
    assert body["signed_by_name"] == "doctor"
    assert audit_rows(Action.NOTE_SIGNED, note["id"]) == 1

    # signing twice is a conflict
    assert api.post(f"/api/notes/{note['id']}/sign/", {}, format="json").status_code == 409


def test_signed_note_edit_rejected_at_api(practitioner, note_id):
    api, _, note = note_id
    assert api.post(f"/api/notes/{note['id']}/sign/", {}, format="json").status_code == 200

    resp = api.patch(
        PATCH_PATH.format(note=note["id"]),
        {"version": 0, "content": "sneaky edit"},
        format="json",
    )
    assert resp.status_code == 409
    assert "immutable" in resp.json()["detail"].lower()


def test_signed_note_rejected_at_orm_and_sql(practitioner, note_id):
    api, _, note = note_id
    assert api.post(f"/api/notes/{note['id']}/sign/", {}, format="json").status_code == 200

    # layer 1: the Django model guard refuses before SQL is even generated
    row = SessionNote.objects.get(pk=note["id"])
    row.version = 99
    with pytest.raises(ValueError):
        row.save()

    # layer 2: the Postgres trigger refuses raw SQL for ANY client
    with pytest.raises(DatabaseError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE notes_sessionnote SET version = 99 WHERE id = %s",
                    [note["id"]],
                )

    # signed rows cannot be deleted either (same two layers)
    with pytest.raises(DatabaseError):
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM notes_sessionnote WHERE id = %s", [note["id"]])


# --------------------------------------------------------------------------- #
# Addenda: corrections beneath a signed note
# --------------------------------------------------------------------------- #


def test_addendum_renders_beneath_signed_note(practitioner, note_id):
    api, _, note = note_id
    assert api.post(f"/api/notes/{note['id']}/sign/", {}, format="json").status_code == 200

    added = api.post(
        f"/api/notes/{note['id']}/addenda/",
        {"content": "Correction: session was 60 minutes, not 50."},
        format="json",
    )
    assert added.status_code == 200
    assert added.json()["addendum_count"] == 1

    fresh = api.get(NOTE_PATH.format(appt=note["appointment_id"])).json()
    assert len(fresh["addenda"]) == 1
    assert fresh["addenda"][0]["content"] == "Correction: session was 60 minutes, not 50."
    assert fresh["addenda"][0]["author_name"] == "doctor"
    # the signed body itself is untouched
    assert fresh["content"] == "Client arrived on time."


def test_addendum_rejected_on_draft(practitioner, note_id):
    api, _, note = note_id
    resp = api.post(
        f"/api/notes/{note['id']}/addenda/", {"content": "premature"}, format="json"
    )
    assert resp.status_code == 400


# --------------------------------------------------------------------------- #
# Worklist endpoints: the Session Notes tab
# --------------------------------------------------------------------------- #


def test_notes_list_carries_context_but_never_content(practitioner, note_id):
    api, _, note = note_id
    resp = api.get("/api/notes/")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == note["id"]
    assert row["client_name"]  # appointment context for the worklist
    assert row["appointment_status"] == "SCHEDULED"
    # list payloads are metadata only — content never leaves the audited read
    assert "content" not in row
    assert "addenda" not in row


def test_practitioner_worklist_is_author_scoped(
    practitioner, other_practitioner, make_appointment
):
    api_a, user_a = practitioner
    api_b, user_b = other_practitioner

    note_a = api_a.post(
        NOTE_PATH.format(appt=make_appointment(user_a).pk),
        {"content": "mine"},
        format="json",
    ).json()
    note_b = api_b.post(
        NOTE_PATH.format(appt=make_appointment(user_b).pk),
        {"content": "theirs"},
        format="json",
    ).json()

    ids_a = {row["id"] for row in api_a.get("/api/notes/").json()}
    ids_b = {row["id"] for row in api_b.get("/api/notes/").json()}
    assert ids_a == {note_a["id"]}
    assert ids_b == {note_b["id"]}


def test_owner_and_auditor_see_the_full_worklist(
    owner, auditor, practitioner, other_practitioner, make_appointment
):
    api_owner, _ = owner
    api_aud, _ = auditor
    api_a, user_a = practitioner
    api_b, user_b = other_practitioner

    for api, user in ((api_a, user_a), (api_b, user_b)):
        assert (
            api.post(
                NOTE_PATH.format(appt=make_appointment(user).pk),
                {"content": "note"},
                format="json",
            ).status_code
            == 201
        )

    owner_rows = api_owner.get("/api/notes/").json()
    auditor_rows = api_aud.get("/api/notes/").json()
    assert len(owner_rows) == 2
    assert len(auditor_rows) == 2
    for row in owner_rows + auditor_rows:
        assert "content" not in row


def test_frontdesk_cannot_reach_worklists(frontdesk, auditor):
    api_front, _ = frontdesk
    api_aud, _ = auditor
    assert api_front.get("/api/notes/").status_code == 403
    assert api_front.get("/api/notes/needed/").status_code == 403
    # the auditor reads metadata, not the writing worklist
    assert api_aud.get("/api/notes/needed/").status_code == 403


def test_needed_lists_completed_sessions_without_notes(practitioner, make_appointment):
    api, user = practitioner
    from scheduling.models import AppointmentStatus

    done_unnoted = make_appointment(user, status=AppointmentStatus.COMPLETED, days_ahead=-1)
    done_noted = make_appointment(user, status=AppointmentStatus.COMPLETED, days_ahead=-2)
    upcoming = make_appointment(user)  # SCHEDULED, future

    assert (
        api.post(
            NOTE_PATH.format(appt=done_noted.pk), {"content": "already written"}, format="json"
        ).status_code
        == 201
    )

    resp = api.get("/api/notes/needed/")
    assert resp.status_code == 200
    ids = {row["id"] for row in resp.json()}
    assert done_unnoted.pk in ids
    assert done_noted.pk not in ids  # has a note
    assert upcoming.pk not in ids  # not completed yet
    # rows carry the calendar payload shape (client_name etc.)
    row = next(r for r in resp.json() if r["id"] == done_unnoted.pk)
    assert row["client_name"]
    assert row["status"] == "COMPLETED"


def test_worklists_filter_by_client(practitioner, make_appointment, make_client):
    """The Session Notes tab client search: both the notes list and the
    needed-worklist narrow to one client."""
    api, user = practitioner
    from scheduling.models import AppointmentStatus

    aarav = make_client(first_name="Aarav", last_name="Sharma")
    priya = make_client(first_name="Priya", last_name="Patel")

    def appt_for(client, days_ahead, status):
        return make_appointment(user, status=status, days_ahead=days_ahead, client=client)

    aarav_noted = appt_for(aarav, -1, AppointmentStatus.COMPLETED)
    priya_unnoted = appt_for(priya, -2, AppointmentStatus.COMPLETED)
    assert (
        api.post(
            NOTE_PATH.format(appt=aarav_noted.pk), {"content": "aarav note"}, format="json"
        ).status_code
        == 201
    )

    only_aarav = api.get(f"/api/notes/?client_id={aarav.pk}").json()
    assert [row["client_name"] for row in only_aarav] == ["Aarav Sharma"]
    assert all(row["client_id"] == aarav.pk for row in only_aarav)

    needed_aarav = api.get(f"/api/notes/needed/?client_id={aarav.pk}").json()
    assert needed_aarav == []  # Aarav's completed session has a note

    needed_priya = api.get(f"/api/notes/needed/?client_id={priya.pk}").json()
    assert [row["id"] for row in needed_priya] == [priya_unnoted.pk]

    # non-numeric client_id is ignored, not a 500
    assert api.get("/api/notes/?client_id=all").status_code == 200


# --------------------------------------------------------------------------- #
# Encryption at rest
# --------------------------------------------------------------------------- #


def test_database_holds_ciphertext_not_content(practitioner, note_id):
    _, _, note = note_id
    row = SessionNote.objects.get(pk=note["id"])

    raw = bytes(row.content_ct)
    assert b"Client arrived on time." not in raw  # DB dump shows ciphertext
    assert row.content_key_ref  # plus an opaque key reference
    # and the value round-trips through the KeyProvider seam
    assert row.content == "Client arrived on time."
