"""Note state-machine errors surfaced as HTTP 409 (same pattern as
scheduling.conflicts.SchedulingConflict)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import APIException


class NoteConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Note conflict."
    default_code = "note_conflict"
