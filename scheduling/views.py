"""Appointments API (plan §4 Phase 3).

All writes go through the service layer — this module only parses input,
resolves org-scoped objects, and formats responses. Status transitions are
explicit endpoints (never via PATCH), so every change is audited.
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from django.utils import timezone as dj_timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.policy import MethodActionPermission, get_org
from clients.models import Client
from resources.models import Resource

from . import services
from .conflicts import SchedulingConflict
from .models import ACTIVE_STATUSES, Appointment, AppointmentStatus, SessionMode
from .serializers import (
    AppointmentSerializer,
    CancelSerializer,
    CreateAppointmentSerializer,
    RescheduleSerializer,
    RoomAssignSerializer,
)

User = get_user_model()


def _appointment(request, pk):
    return get_object_or_404(Appointment, pk=pk, org=get_org(request.user))


def _base_queryset(org):
    return (
        Appointment.objects.filter(org=org)
        .select_related("client", "practitioner")
        .prefetch_related("resource_bookings__resource")
    )


class AppointmentListCreateView(APIView):
    required_actions = {"GET": ("schedule.view",), "POST": ("schedule.manage",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        org = get_org(request.user)
        start = parse_datetime(request.query_params.get("start") or "")
        end = parse_datetime(request.query_params.get("end") or "")
        if start is None:
            start = dj_timezone.now() - timedelta(days=7)
        if end is None:
            end = dj_timezone.now() + timedelta(days=31)

        queryset = _base_queryset(org).filter(start_at__gte=start, start_at__lt=end)
        mode = (request.query_params.get("mode") or "").strip().upper()
        if mode:
            queryset = queryset.filter(mode=mode)
        status_param = (request.query_params.get("status") or "").strip().upper()
        if status_param:
            queryset = queryset.filter(status=status_param)
        client_id = (request.query_params.get("client_id") or "").strip()
        if client_id.isdigit():
            queryset = queryset.filter(client_id=int(client_id))
        return Response(AppointmentSerializer(queryset, many=True).data)

    def post(self, request):
        serializer = CreateAppointmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        org = get_org(request.user)
        client = get_object_or_404(Client, pk=data["client_id"], org=org)
        practitioner = (
            get_object_or_404(User, pk=data["practitioner_id"])
            if data["practitioner_id"]
            else request.user
        )
        room = (
            get_object_or_404(Resource, pk=data["room_id"], org=org)
            if data["room_id"]
            else None
        )
        recurrence = data["recurrence"]

        if recurrence is not None and room is not None:
            raise SchedulingConflict(
                "Recurring sessions start without a room — assign rooms per occurrence."
            )

        if recurrence is not None:
            series = services.create_series(
                org=org,
                client=client,
                practitioner=practitioner,
                mode=data["mode"],
                start_at=data["start_at"],
                duration_min=data["duration_min"],
                meeting_url=data["meeting_url"],
                byweekday=recurrence["byweekday"],
                interval=recurrence["interval"],
                until_date=recurrence["until"],
                count=recurrence["count"],
                request=request,
            )
            first = series.appointments.order_by("start_at").first()
            body = AppointmentSerializer(first).data
            body["series_created"] = series.appointments.count()
            return Response(body, status=status.HTTP_201_CREATED)

        appointment = services.create_appointment(
            org=org,
            client=client,
            practitioner=practitioner,
            mode=data["mode"],
            start_at=data["start_at"],
            duration_min=data["duration_min"],
            meeting_url=data["meeting_url"],
            room=room,
            request=request,
        )
        return Response(AppointmentSerializer(appointment).data, status=status.HTTP_201_CREATED)


class AppointmentDetailView(APIView):
    required_actions = {
        "GET": ("schedule.view",),
        "PATCH": ("schedule.manage",),
    }
    permission_classes = [MethodActionPermission]

    def get(self, request, pk):
        appointment = _appointment(request, pk)
        return Response(AppointmentSerializer(appointment).data)

    def patch(self, request, pk):
        appointment = _appointment(request, pk)
        serializer = RescheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        kwargs = {}
        if data["start_at"] is not None:
            kwargs["start_at"] = data["start_at"]
        if data["duration_min"] is not None:
            kwargs["duration_min"] = data["duration_min"]
        if data["mode"] is not None:
            kwargs["mode"] = data["mode"]
        if "meeting_url" in request.data:
            kwargs["meeting_url"] = data["meeting_url"]

        appointment = services.reschedule_appointment(appointment, request=request, **kwargs)
        if "logistics_note" in request.data:
            appointment.logistics_note = data["logistics_note"]
            appointment.save(update_fields=["logistics_note", "updated_at"])
        return Response(AppointmentSerializer(appointment).data)


class _StatusActionView(APIView):
    """Shared shape for the explicit status-transition endpoints."""

    required_actions = {"POST": ("schedule.manage",)}
    permission_classes = [MethodActionPermission]
    target: AppointmentStatus

    def post(self, request, pk):
        appointment = _appointment(request, pk)
        reason = ""
        if self.target == AppointmentStatus.CANCELED:
            serializer = CancelSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            reason = serializer.validated_data["reason"]
        appointment = services.transition_status(
            appointment, self.target, request=request, actor=request.user,
            cancel_reason=reason,
        )
        return Response(AppointmentSerializer(appointment).data)


class ConfirmView(_StatusActionView):
    target = AppointmentStatus.CONFIRMED


class CompleteView(_StatusActionView):
    target = AppointmentStatus.COMPLETED


class NoShowView(_StatusActionView):
    target = AppointmentStatus.NO_SHOW


class CancelView(_StatusActionView):
    target = AppointmentStatus.CANCELED


class ReopenView(APIView):
    """Reopen a canceled/no-show/completed session back to SCHEDULED — the
    room is given back if still free, else the session reopens roomPending."""

    required_actions = {"POST": ("schedule.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        appointment = _appointment(request, pk)
        appointment, room_note = services.reopen_appointment(
            appointment, request=request, actor=request.user
        )
        body = AppointmentSerializer(appointment).data
        body["room_note"] = room_note
        return Response(body)


class RoomView(APIView):
    """Assign or unassign the room (the roomPending flow — plan §4 Phase 3)."""

    required_actions = {"POST": ("schedule.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        appointment = _appointment(request, pk)
        serializer = RoomAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        room_id = serializer.validated_data["room_id"]

        if room_id is None:
            services.unassign_room(appointment, request=request)
        else:
            room = get_object_or_404(Resource, pk=room_id, org=get_org(request.user))
            services.assign_room(appointment, room, request=request)
        return Response(AppointmentSerializer(appointment).data)


class ForkView(APIView):
    """"This and following" — fork the series at this occurrence."""

    required_actions = {"POST": ("schedule.manage",)}
    permission_classes = [MethodActionPermission]

    def post(self, request, pk):
        appointment = _appointment(request, pk)
        new_series = services.fork_series(appointment, request=request, actor=request.user)
        body = AppointmentSerializer(
            new_series.appointments.order_by("start_at").first()
        ).data
        body["new_series_id"] = new_series.pk
        return Response(body)


class RoomNeededView(APIView):
    """The reminder: upcoming OFFLINE sessions with no room booked yet."""

    required_actions = {"GET": ("schedule.view",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        org = get_org(request.user)
        queryset = (
            _base_queryset(org)
            .filter(
                mode=SessionMode.OFFLINE,
                status__in=[s.value for s in ACTIVE_STATUSES],
                start_at__gte=dj_timezone.now() - timedelta(hours=1),
            )
            .exclude(resource_bookings__is_active=True)
            .order_by("start_at")[:15]
        )
        return Response(AppointmentSerializer(queryset, many=True).data)
