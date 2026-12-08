"""Notes API (plan §4 Phase 4).

Org scoping and role checks follow the house pattern (org from the session's
profile, never request input; MethodActionPermission wired to the policy
engine). Object-level rules — author-only reads for practitioners,
break-glass for owner/admin — live in services and are applied here before
any content is decrypted or audited (plan §3).
"""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from django.utils import timezone as dj_timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.policy import MethodActionPermission, can, get_org
from audit.models import Action
from audit.services import audit
from scheduling.models import Appointment, AppointmentStatus
from scheduling.serializers import AppointmentSerializer

from . import services
from .models import SessionNote
from .serializers import (
    AddendumCreateSerializer,
    NoteCreateSerializer,
    NoteDetailSerializer,
    NoteListSerializer,
    NoteMetaSerializer,
    NoteUpdateSerializer,
)

# Readers in some form: content viewers (author / break-glass) and the
# auditor's meta-only view (plan §3 matrix).
NOTE_READ_ACTIONS = ("notes.view", "notes.meta")


def _appointment(request, pk):
    return get_object_or_404(Appointment, pk=pk, org=get_org(request.user))


def _note(request, pk):
    return get_object_or_404(SessionNote, pk=pk, org=get_org(request.user))


def _note_with_relations(request, pk):
    return get_object_or_404(
        SessionNote.objects.select_related("author", "signed_by", "client").prefetch_related(
            "addenda__author"
        ),
        pk=pk,
        org=get_org(request.user),
    )


class NoteListView(APIView):
    """GET /api/notes/ — the Session Notes worklist (metadata only)."""

    required_actions = {"GET": ("notes.view", "notes.meta")}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        org = get_org(request.user)
        queryset = (
            SessionNote.objects.filter(org=org)
            .select_related("appointment", "client", "author")
            .prefetch_related("addenda")
            .order_by("-appointment__start_at")
        )
        client_id = (request.query_params.get("client_id") or "").strip()
        if client_id.isdigit():
            queryset = queryset.filter(client_id=int(client_id))
        if not services.sees_all_notes(request.user):
            queryset = queryset.filter(author=request.user)
        return Response(NoteListSerializer(queryset, many=True).data)


class NotesNeededView(APIView):
    """GET /api/notes/needed/ — completed past sessions still without a note.

    The tab's worklist: what to write next. Auditor has no notes.view, so
    this stays practitioner/owner only; a practitioner sees their own
    sessions, owner/admin the whole practice.
    """

    required_actions = {"GET": ("notes.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        org = get_org(request.user)
        queryset = Appointment.objects.filter(
            org=org,
            status=AppointmentStatus.COMPLETED,
            start_at__lt=dj_timezone.now(),
            note__isnull=True,
        ).select_related("client", "practitioner")
        client_id = (request.query_params.get("client_id") or "").strip()
        if client_id.isdigit():
            queryset = queryset.filter(client_id=int(client_id))
        if not services.sees_all_notes(request.user):
            queryset = queryset.filter(practitioner=request.user)
        queryset = (
            queryset.prefetch_related("resource_bookings__resource")
            .order_by("-start_at")[:200]
        )
        return Response(AppointmentSerializer(queryset, many=True).data)


class AppointmentNoteView(APIView):
    """GET/POST /api/appointments/<pk>/note/ — read or create the session's note."""

    required_actions = {
        "GET": NOTE_READ_ACTIONS,
        "POST": ("notes.edit",),
    }
    permission_classes = [MethodActionPermission]

    def get(self, request, pk):
        appointment = _appointment(request, pk)
        note = get_object_or_404(
            SessionNote.objects.select_related("author", "signed_by", "client").prefetch_related(
                "addenda__author"
            ),
            appointment=appointment,
        )

        # Auditor: metadata only — the meta serializer has no content field,
        # so clinical text is absent from the payload by construction.
        if not can(request.user, "notes.view"):
            return Response(NoteMetaSerializer(note).data)

        access = services.read_access(request.user, note)
        if access is None:
            raise PermissionDenied("Only the note's author may read it.")

        audit(
            Action.NOTE_VIEWED
            if access == "author"
            else Action.NOTE_BREAK_GLASS_VIEWED,
            request=request,
            actor=request.user,
            org=note.org,
            entity_type="session_note",
            entity_id=note.pk,
        )
        return Response(NoteDetailSerializer(note).data)

    def post(self, request, pk):
        appointment = _appointment(request, pk)
        serializer = NoteCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        note = services.create_note(
            user=request.user,
            appointment=appointment,
            template=data["template"],
            content=data["content"],
            request=request,
        )
        return Response(NoteDetailSerializer(note).data, status=status.HTTP_201_CREATED)


class NoteDetailView(APIView):
    """PATCH /api/notes/<pk>/ — autosaved draft edits (optimistic version)."""

    required_actions = {"PATCH": ("notes.edit",)}
    permission_classes = [MethodActionPermission]

    def patch(self, request, pk):
        note = _note(request, pk)
        serializer = NoteUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        updated = services.update_draft(
            user=request.user,
            note=note,
            expected_version=data["version"],
            content=data["content"],
            template=data["template"],
            request=request,
        )
        return Response(NoteDetailSerializer(updated).data)


class NoteSignView(APIView):
    """POST /api/notes/<pk>/sign/ — DRAFT → SIGNED, one-way and audited."""

    required_actions = {"POST": ("notes.sign",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        note = _note(request, pk)
        signed = services.sign_note(user=request.user, note=note, request=request)
        return Response(NoteDetailSerializer(signed).data)


class NoteAddendumView(APIView):
    """POST /api/notes/<pk>/addenda/ — corrections beneath a signed note."""

    required_actions = {"POST": ("notes.edit",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        note = _note(request, pk)
        serializer = AddendumCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.add_addendum(
            user=request.user,
            note=note,
            content=serializer.validated_data["content"],
            request=request,
        )
        # fresh fetch so the response's addenda list includes the new row
        note = _note_with_relations(request, pk)
        return Response(NoteDetailSerializer(note).data)
