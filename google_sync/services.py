"""Push engine (plan §4 Phase 3.5): every appointment change mirrors to
Google. Runs in the q2 worker; failures are logged, never fatal — the
nightly reconcile sweep heals drift. Titles carry client names (a recorded
DPDP choice; the initials-only mode is one setting away)."""

from __future__ import annotations

import logging

from django.utils import timezone as dj_timezone

from scheduling.models import Appointment, AppointmentStatus, SessionMode

from . import calendar_api
from .models import GoogleConnection

logger = logging.getLogger(__name__)


def _display_name(appointment, use_initials: bool) -> str:
    client = appointment.client
    if not use_initials:
        return client.display_name or client.first_name
    parts = [p[0].upper() for p in (client.first_name, client.last_name) if p]
    return f"{'.'.join(parts)}." if parts else "Client"


def build_event_body(appointment: Appointment, use_initials: bool) -> dict:
    """The mirrored event: client name in the title (or initials), room in
    the location for in-person sessions, meeting link in the description
    for online ones. Times are absolute UTC instants."""
    room_row = (
        appointment.resource_bookings.filter(is_active=True)
        .select_related("resource")
        .first()
    )
    summary = f"{_display_name(appointment, use_initials)} — therapy session"
    body: dict = {
        "summary": summary,
        "start": {"dateTime": appointment.start_at.isoformat()},
        "end": {"dateTime": appointment.end_at.isoformat()},
    }
    if appointment.mode == SessionMode.ONLINE:
        if appointment.meeting_url:
            body["description"] = f"Online session: {appointment.meeting_url}"
    elif room_row is not None:
        body["location"] = room_row.resource.name
    return body


def _connection() -> GoogleConnection | None:
    return GoogleConnection.objects.first()


def push_appointment(appointment_id: int) -> bool:
    """Mirror one appointment to Google. Canceled sessions delete their
    event (and clear the mirror id, so a reopen creates a fresh one)."""
    connection = _connection()
    if connection is None:
        return False
    try:
        appointment = Appointment.objects.select_related("client").get(pk=appointment_id)
    except Appointment.DoesNotExist:
        return False

    try:
        token = connection.get_access_token()
        calendar_id = connection.calendar_id

        if appointment.status == AppointmentStatus.CANCELED:
            if appointment.google_event_id:
                calendar_api.delete_event(
                    calendar_id, token, appointment.google_event_id
                )
                appointment.google_event_id = ""
                appointment.save(update_fields=["google_event_id"])
        else:
            body = build_event_body(appointment, connection.use_initials)
            if appointment.google_event_id:
                if not calendar_api.update_event(
                    calendar_id, token, appointment.google_event_id, body
                ):
                    appointment.google_event_id = ""  # vanished on Google → recreate
            if not appointment.google_event_id:
                appointment.google_event_id = calendar_api.insert_event(
                    calendar_id, token, body
                )
            appointment.save(update_fields=["google_event_id"])

        GoogleConnection.objects.filter(pk=connection.pk).update(
            last_synced_at=dj_timezone.now()
        )
        return True
    except Exception:  # noqa: BLE001 — Google must never break a booking
        logger.exception("google push failed for appointment %s", appointment_id)
        return False


def delete_remote_event(appointment_id: int, google_event_id: str) -> bool:
    """Best-effort remote delete (appointment row already gone locally)."""
    connection = _connection()
    if connection is None or not google_event_id:
        return False
    try:
        calendar_api.delete_event(
            connection.calendar_id, connection.get_access_token(), google_event_id
        )
        return True
    except Exception:  # noqa: BLE001
        logger.exception("google delete failed for event %s", google_event_id)
        return False


def reconcile_upcoming(days: int = 60) -> int:
    """Nightly sweep: re-push every active appointment in the window so
    outages and missed signals self-heal (idempotent)."""
    from django_q.tasks import async_task

    horizon = dj_timezone.now() + dj_timezone.timedelta(days=days)
    ids = list(
        Appointment.objects.filter(
            status__in=[AppointmentStatus.SCHEDULED, AppointmentStatus.CONFIRMED],
            start_at__lte=horizon,
            start_at__gte=dj_timezone.now() - dj_timezone.timedelta(days=90),
        ).values_list("id", flat=True)
    )
    for appointment_id in ids:
        async_task("google_sync.services.push_appointment", appointment_id, timeout=300)
    return len(ids)
