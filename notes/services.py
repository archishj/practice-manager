"""Notes service layer — the ONLY path that writes session notes (same
one-enforcement-point rule as scheduling). Encryption, state-machine guards,
optimistic versioning and audit entries all happen here, inside the same
transactions as the writes they describe (plan §3).

Callers pass the acting user explicitly; `request` is optional metadata for
the audit trail (IP / user agent), so seeds and background jobs can use the
same write path as the API.

Object-level rules (plan §3 matrix — role-level checks already ran in the view):
- read content: the author always; OWNER/ADMIN via break-glass (audited as
  NOTE_BREAK_GLASS_VIEWED); a practitioner who is not the author never (v1);
- edit / sign / addenda: the author, or OWNER/ADMIN (audited either way).
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone as dj_timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from accounts.models import Role
from accounts.policy import get_staff_profile
from audit.models import Action
from audit.services import audit
from scheduling.models import Appointment

from .exceptions import NoteConflict
from .models import NoteAddendum, NoteStatus, NoteTemplate, SessionNote


def _is_privileged(user) -> bool:
    profile = get_staff_profile(user)
    return profile is not None and profile.role in (Role.OWNER, Role.ADMIN)


def read_access(user, note: SessionNote) -> str | None:
    """"author", "break_glass", or None (must not see content at all)."""
    if user.pk == note.author_id:
        return "author"
    if _is_privileged(user):
        return "break_glass"
    return None


def assert_can_edit(user, note: SessionNote) -> None:
    """Object-level guard for edits, signing and addenda (plan §3)."""
    if user.pk != note.author_id and not _is_privileged(user):
        raise PermissionDenied("Only the note's author may change it.")


def sees_all_notes(user) -> bool:
    """Whether the notes worklist spans the whole practice: owner/admin
    (break-glass authority) and the auditor (meta-only lane). A practitioner
    sees their own authored notes only (v1 author-only reads)."""
    profile = get_staff_profile(user)
    return profile is not None and profile.role in (Role.OWNER, Role.ADMIN, Role.AUDITOR)


def _audit_note(action: Action, *, request, actor, note: SessionNote) -> None:
    """Metadata only — never note content (plan §3: logs stay safe by design)."""
    audit(
        action,
        request=request,
        actor=actor,
        org=note.org,
        entity_type="session_note",
        entity_id=note.pk,
    )


@transaction.atomic
def create_note(
    *, user, appointment: Appointment, template: str, content: str, request=None
) -> SessionNote:
    if SessionNote.objects.filter(appointment=appointment).exists():
        raise NoteConflict("A note already exists for this session.")

    note = SessionNote(
        org=appointment.org,
        appointment=appointment,
        client=appointment.client,
        author=user,
        template=template or NoteTemplate.SOAP,
    )
    note.set_content(content)
    note.save()
    _audit_note(Action.NOTE_EDITED, request=request, actor=user, note=note)  # first edit
    return note


@transaction.atomic
def update_draft(
    *,
    user,
    note: SessionNote,
    expected_version: int,
    content: str,
    template=None,
    request=None,
) -> SessionNote:
    locked = SessionNote.objects.select_for_update().get(pk=note.pk)

    if locked.status == NoteStatus.SIGNED:
        raise NoteConflict("This note is signed and immutable — add an addendum instead.")

    assert_can_edit(user, locked)

    if locked.version != expected_version:
        raise NoteConflict(
            "This note was edited in another window. Reload to get the current version."
        )

    locked.set_content(content)
    if template:
        locked.template = template
    locked.version += 1
    locked.save(
        update_fields=["content_ct", "content_key_ref", "template", "version", "updated_at"]
    )
    _audit_note(Action.NOTE_EDITED, request=request, actor=user, note=locked)
    return locked


@transaction.atomic
def sign_note(*, user, note: SessionNote, request=None) -> SessionNote:
    locked = SessionNote.objects.select_for_update().get(pk=note.pk)

    if locked.status == NoteStatus.SIGNED:
        raise NoteConflict("This note is already signed.")

    assert_can_edit(user, locked)

    # After this write every later save() raises: Django guard first, then the
    # Postgres trigger (migration 0002) — corrections are addenda from here on.
    locked.status = NoteStatus.SIGNED
    locked.signed_at = dj_timezone.now()
    locked.signed_by = user
    locked.save(update_fields=["status", "signed_at", "signed_by", "updated_at"])
    _audit_note(Action.NOTE_SIGNED, request=request, actor=user, note=locked)
    return locked


@transaction.atomic
def add_addendum(*, user, note: SessionNote, content: str, request=None) -> SessionNote:
    locked = SessionNote.objects.select_for_update().get(pk=note.pk)

    if locked.status != NoteStatus.SIGNED:
        raise ValidationError(
            "Addenda are for signed notes — a draft can still be edited directly."
        )

    assert_can_edit(user, locked)

    addendum = NoteAddendum(note=locked, author=user)
    addendum.set_content(content, key_ref=locked.content_key_ref)
    addendum.save()
    _audit_note(Action.NOTE_EDITED, request=request, actor=user, note=locked)
    return locked
