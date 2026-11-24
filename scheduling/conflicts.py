"""Conflict detection: friendly pre-checks + the 409 exception.

The DB exclusion constraints are the hard guarantee; these helpers give
human-readable errors BEFORE the insert (and the service translates late
IntegrityErrors into the same 409).
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import APIException

from .models import ACTIVE_STATUSES, Appointment


class SchedulingConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Scheduling conflict."
    default_code = "scheduling_conflict"


def overlapping_practitioner(practitioner, start_at, end_at, exclude_pk=None):
    """Active appointments for this practitioner whose buffered range overlaps."""
    queryset = Appointment.objects.filter(
        practitioner=practitioner,
        status__in=[s.value for s in ACTIVE_STATUSES],
        buffered_start__lt=end_at,
        buffered_end__gt=start_at,
    ).select_related("client", "practitioner")
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset


def overlapping_room(resource, start_at, end_at, exclude_appointment=None):
    """Active bookings for this room whose buffered range overlaps."""
    from .models import AppointmentResource

    queryset = AppointmentResource.objects.filter(
        resource=resource,
        is_active=True,
        appointment__status__in=[s.value for s in ACTIVE_STATUSES],
        buffered_start__lt=end_at,
        buffered_end__gt=start_at,
    ).select_related("appointment", "appointment__client", "resource")
    if exclude_appointment is not None:
        queryset = queryset.exclude(appointment=exclude_appointment)
    return queryset
