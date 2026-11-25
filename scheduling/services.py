"""Scheduling service layer — the ONLY path that writes appointments (plan §1:
one enforcement point). Conflict pre-checks, blackout/availability validation,
room sync, recurrence materialization, event publishing and audit all live
here, in the same transactions as the writes they describe."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone as dj_timezone

from audit.models import Action
from audit.services import audit
from clients.models import Client
from core.events import publish
from resources.models import AvailabilityRule, Resource, RuleKind

from .conflicts import (
    SchedulingConflict,
    overlapping_practitioner,
    overlapping_room,
)
from .models import (
    ACTIVE_STATUSES,
    Appointment,
    AppointmentResource,
    AppointmentStatus,
    RecurrenceSeries,
    SessionMode,
)

WEEKDAY_TO_BYDAY = {0: "MO", 1: "TU", 2: "WE", 3: "TH", 4: "FR", 5: "SA", 6: "SU"}
BYDAY_TO_WEEKDAY = {v: k for k, v in WEEKDAY_TO_BYDAY.items()}


# --------------------------------------------------------------------------
# Availability windows / blackouts
# -------------------------------------------------------------------------- #

def check_blackout(resource: Resource, start_at, end_at) -> None:
    """Validate the slot against the room's availability rules.

    No rules → always available. Any WINDOW rules → only within their union.
    BLACKOUT rules always subtract. Raises SchedulingConflict on violation.
    """
    rules = list(resource.availability_rules.all())
    if not rules:
        return

    tz = ZoneInfo(resource.org.default_timezone)
    local_start = start_at.astimezone(tz)
    local_end = end_at.astimezone(tz)
    if local_start.date() != local_end.date():
        raise SchedulingConflict("Multi-day sessions are not supported — split them.")

    day = local_start.date()
    weekday = day.weekday()

    def _date_in_range(rule: AvailabilityRule) -> bool:
        if rule.valid_from and day < rule.valid_from:
            return False
        if rule.valid_until and day > rule.valid_until:
            return False
        return True

    for rule in rules:
        if rule.kind != RuleKind.BLACKOUT:
            continue
        if rule.weekday is not None and rule.weekday != weekday:
            continue
        if not _date_in_range(rule):
            continue
        if rule.start_time < local_end.time() and rule.end_time > local_start.time():
            suffix = f" — {rule.note}" if rule.note else ""
            raise SchedulingConflict(f"{resource.name} is unavailable then{suffix}.")

    windows = [r for r in rules if r.kind == RuleKind.WINDOW]
    if windows:
        fits = any(
            (rule.weekday is None or rule.weekday == weekday)
            and _date_in_range(rule)
            and rule.start_time <= local_start.time()
            and rule.end_time >= local_end.time()
            for rule in windows
        )
        if not fits:
            raise SchedulingConflict(
                f"{resource.name} is only available during its configured hours."
            )


# --------------------------------------------------------------------------
# Single appointments
# -------------------------------------------------------------------------- #

def _conflict_message(appointment: Appointment) -> str:
    other_local = appointment.start_at.astimezone(
        ZoneInfo(appointment.org.default_timezone)
    )
    return (
        f"Conflicts with {appointment.client.display_name}'s session "
        f"at {other_local:%H:%M}."
    )


def create_appointment(
    *,
    org,
    client: Client,
    practitioner,
    mode: str,
    start_at,
    duration_min: int,
    meeting_url: str = "",
    room: Resource | None = None,
    series: RecurrenceSeries | None = None,
    request=None,
) -> Appointment:
    if mode == SessionMode.ONLINE and room is not None:
        raise SchedulingConflict("An online session cannot book a room.")
    if duration_min < 10 or duration_min > 480:
        raise SchedulingConflict("Duration must be between 10 minutes and 8 hours.")

    end_at = start_at + timedelta(minutes=duration_min)
    if room is not None:
        check_blackout(room, start_at, end_at)

    conflict = overlapping_practitioner(practitioner, start_at, end_at).first()
    if conflict is not None:
        raise SchedulingConflict(_conflict_message(conflict))

    appointment = Appointment.objects.create(
        org=org,
        series=series,
        client=client,
        practitioner=practitioner,
        mode=mode,
        meeting_url=meeting_url,
        start_at=start_at,
        end_at=end_at,
        duration_min=duration_min,
    )
    if room is not None:
        assign_room(appointment, room, request=request)
    audit(
        Action.APPOINTMENT_CREATED,
        request=request,
        actor=practitioner,
        org=org,
        entity_type="appointment",
        entity_id=appointment.pk,
    )
    return appointment


def reschedule_appointment(
    appointment: Appointment,
    *,
    start_at=None,
    duration_min=None,
    mode=None,
    meeting_url=None,
    request=None,
) -> Appointment:
    if appointment.status not in ACTIVE_STATUSES:
        raise SchedulingConflict("Only scheduled or confirmed sessions can be moved.")

    new_start = start_at or appointment.start_at
    new_duration = duration_min or appointment.duration_min
    new_end = new_start + timedelta(minutes=new_duration)

    active_room_row = (
        appointment.resource_bookings.filter(is_active=True).select_related("resource").first()
    )
    if active_room_row is not None:
        check_blackout(active_room_row.resource, new_start, new_end)

    conflict = overlapping_practitioner(
        appointment.practitioner, new_start, new_end, exclude_pk=appointment.pk
    ).first()
    if conflict is not None:
        raise SchedulingConflict(_conflict_message(conflict))

    try:
        with transaction.atomic():
            if start_at is not None:
                appointment.start_at = new_start
            if duration_min is not None:
                appointment.duration_min = new_duration
            appointment.end_at = new_end
            if mode is not None and mode != appointment.mode:
                appointment.mode = mode
                if mode == SessionMode.ONLINE:
                    # going online frees the room
                    appointment.resource_bookings.filter(is_active=True).update(is_active=False)
            if meeting_url is not None:
                appointment.meeting_url = meeting_url
            appointment.buffered_start = None  # recompute from the new times
            appointment.buffered_end = None
            appointment.version += 1
            appointment.save()
            # keep room rows' denormalized buffers in sync (constraint re-checks)
            appointment.resource_bookings.filter(is_active=True).update(
                buffered_start=appointment.buffered_start,
                buffered_end=appointment.buffered_end,
            )
    except IntegrityError as exc:
        raise SchedulingConflict("That slot was just taken — pick another.") from exc

    audit(
        Action.APPOINTMENT_RESCHEDULED,
        request=request,
        actor=appointment.practitioner,
        org=appointment.org,
        entity_type="appointment",
        entity_id=appointment.pk,
    )
    return appointment


# --------------------------------------------------------------------------
# Rooms
# -------------------------------------------------------------------------- #

def assign_room(appointment: Appointment, room: Resource, *, request=None) -> None:
    if appointment.status not in ACTIVE_STATUSES:
        raise SchedulingConflict("Canceled or completed sessions can't book rooms.")
    if appointment.mode == SessionMode.ONLINE:
        raise SchedulingConflict("An online session cannot book a room.")
    check_blackout(room, appointment.start_at, appointment.end_at)

    conflict = overlapping_room(
        room, appointment.start_at, appointment.end_at, exclude_appointment=appointment
    ).first()
    if conflict is not None:
        raise SchedulingConflict(
            f"{room.name} is already booked for "
            f"{conflict.appointment.client.display_name}'s session at "
            f"{conflict.appointment.start_at:%H:%M}."
        )

    try:
        with transaction.atomic():
            appointment.resource_bookings.filter(is_active=True).update(is_active=False)
            AppointmentResource.objects.create(
                appointment=appointment,
                resource=room,
                is_active=True,
                buffered_start=appointment.buffered_start,
                buffered_end=appointment.buffered_end,
            )
    except IntegrityError as exc:
        raise SchedulingConflict(
            f"{room.name} was just booked by someone else — pick another room."
        ) from exc

    audit(
        Action.ROOM_ASSIGNED,
        request=request,
        actor=appointment.practitioner,
        org=appointment.org,
        entity_type="appointment",
        entity_id=appointment.pk,
    )


def unassign_room(appointment: Appointment, *, request=None) -> None:
    updated = appointment.resource_bookings.filter(is_active=True).update(is_active=False)
    if updated:
        audit(
            Action.ROOM_UNASSIGNED,
            request=request,
            actor=appointment.practitioner,
            org=appointment.org,
            entity_type="appointment",
            entity_id=appointment.pk,
        )


# --------------------------------------------------------------------------
# Status transitions (never cascades — plan §1 rule 2)
# -------------------------------------------------------------------------- #

_TRANSITION_AUDIT = {
    AppointmentStatus.CONFIRMED: Action.APPOINTMENT_CONFIRMED,
    AppointmentStatus.COMPLETED: Action.APPOINTMENT_COMPLETED,
    AppointmentStatus.CANCELED: Action.APPOINTMENT_CANCELED,
    AppointmentStatus.NO_SHOW: Action.APPOINTMENT_NO_SHOW,
}

_ALLOWED_TRANSITIONS = {
    AppointmentStatus.SCHEDULED: {
        AppointmentStatus.CONFIRMED,
        AppointmentStatus.COMPLETED,
        AppointmentStatus.CANCELED,
        AppointmentStatus.NO_SHOW,
    },
    AppointmentStatus.CONFIRMED: {
        AppointmentStatus.COMPLETED,
        AppointmentStatus.CANCELED,
        AppointmentStatus.NO_SHOW,
    },
}


def transition_status(
    appointment: Appointment,
    to: AppointmentStatus,
    *,
    request=None,
    actor=None,
    cancel_reason: str = "",
) -> Appointment:
    allowed = _ALLOWED_TRANSITIONS.get(appointment.status, set())
    if to not in allowed:
        raise SchedulingConflict(
            f"A {appointment.get_status_display().lower()} session cannot be "
            f"marked {to.label.lower()}."
        )

    with transaction.atomic():
        appointment.status = to
        if to == AppointmentStatus.CANCELED:
            appointment.cancel_reason = (cancel_reason or "")[:255]
            appointment.canceled_at = dj_timezone.now()
            appointment.canceled_by = actor or appointment.practitioner
            # the room frees up; history rows stay with is_active=False
            appointment.resource_bookings.filter(is_active=True).update(is_active=False)
        appointment.save()
        audit(
            _TRANSITION_AUDIT[to],
            request=request,
            actor=actor or appointment.practitioner,
            org=appointment.org,
            entity_type="appointment",
            entity_id=appointment.pk,
        )

    if to == AppointmentStatus.CANCELED:
        publish(
            "appointment.canceled",
            appointment_id=appointment.pk,
            client_id=appointment.client_id,
        )
    if to == AppointmentStatus.COMPLETED:
        publish(
            "appointment.completed",
            appointment_id=appointment.pk,
            client_id=appointment.client_id,
        )
    return appointment


def reopen_appointment(
    appointment: Appointment, *, request=None, actor=None
) -> tuple[Appointment, str | None]:
    """Reopen a canceled/no-show/completed session back to SCHEDULED (owner
    request: status must be changeable after canceling). The room is given
    back if still free; if someone took it meanwhile, the session reopens
    as roomPending. Audited."""

    if appointment.status not in (
        AppointmentStatus.CANCELED,
        AppointmentStatus.NO_SHOW,
        AppointmentStatus.COMPLETED,
    ):
        raise SchedulingConflict("Only canceled, no-show, or completed sessions can reopen.")

    room_note: str | None = None
    with transaction.atomic():
        appointment.status = AppointmentStatus.SCHEDULED
        appointment.cancel_reason = ""
        appointment.canceled_at = None
        appointment.canceled_by = None
        appointment.save()
        # try to give the room back (savepoint: failure doesn't abort reopen)
        last_row = (
            appointment.resource_bookings.filter(is_active=False)
            .select_related("resource")
            .order_by("-id")
            .first()
        )
        if last_row is not None:
            last_row.is_active = True
            last_row.buffered_start = appointment.buffered_start
            last_row.buffered_end = appointment.buffered_end
            try:
                with transaction.atomic():
                    last_row.save(
                        update_fields=["is_active", "buffered_start", "buffered_end"]
                    )
                room_note = f"{last_row.resource.name} re-booked."
            except IntegrityError:
                room_note = (
                    f"{last_row.resource.name} was booked by someone else meanwhile — "
                    "pick another room."
                )

    audit(
        Action.APPOINTMENT_REOPENED,
        request=request,
        actor=actor or appointment.practitioner,
        org=appointment.org,
        entity_type="appointment",
        entity_id=appointment.pk,
    )
    return appointment, room_note


# --------------------------------------------------------------------------
# Recurrence
# -------------------------------------------------------------------------- #

def build_rule_text(
    dtstart_local_naive: datetime,
    byweekday: list[int],
    interval: int = 1,
    until_date: date | None = None,
    count: int | None = None,
) -> str:
    """Full RFC-5545 text with a naive-local DTSTART (zone kept on the series)."""
    days = [WEEKDAY_TO_BYDAY[w] for w in byweekday]
    parts = ["FREQ=WEEKLY", f"INTERVAL={max(1, interval)}", f"BYDAY={','.join(days)}"]
    if until_date:
        parts.append("UNTIL=" + until_date.strftime("%Y%m%dT235959"))
    elif count:
        parts.append(f"COUNT={max(1, count)}")
    return "\n".join(
        [
            f"DTSTART:{dtstart_local_naive.strftime('%Y%m%dT%H%M%S')}",
            "RRULE:" + ";".join(parts),
        ]
    )


def create_series(
    *,
    org,
    client: Client,
    practitioner,
    mode: str,
    start_at,
    duration_min: int,
    meeting_url: str = "",
    byweekday: list[int],
    interval: int = 1,
    until_date: date | None = None,
    count: int | None = None,
    request=None,
) -> RecurrenceSeries:
    """Create a recurring series and materialize its first horizon of instances.

    Note: recurring instances start roomPending (rooms are assigned per
    occurrence by the owner — plan §4 Phase 3, "room booked manually").
    """
    if mode == SessionMode.ONLINE and not meeting_url:
        pass  # an online series without a URL is allowed; it can be added later
    tz_name = org.default_timezone
    tz = ZoneInfo(tz_name)
    local_start = start_at.astimezone(tz)

    series = RecurrenceSeries.objects.create(
        org=org,
        client=client,
        practitioner=practitioner,
        mode=mode,
        meeting_url=meeting_url,
        duration_min=duration_min,
        rule_text=build_rule_text(
            local_start.replace(tzinfo=None), byweekday, interval, until_date, count
        ),
        timezone=tz_name,
        horizon_until=local_start.date(),
    )
    materialize_series(series)
    audit(
        Action.SERIES_CREATED,
        request=request,
        actor=practitioner,
        org=org,
        entity_type="series",
        entity_id=series.pk,
    )
    return series


def _series_horizon_end(series: RecurrenceSeries) -> date:
    rule = series.rrule
    if rule._count:
        # A count-bounded series ends at its own final occurrence —
        # materialize all of it, regardless of the calendar horizon.
        return list(rule)[-1].date()
    horizon = dj_timezone.localdate() + timedelta(
        days=30 * settings.RECURRENCE_HORIZON_MONTHS
    )
    rule_until = rule._until
    if rule_until is not None:
        horizon = min(horizon, rule_until.date())
    return horizon


def materialize_series(series: RecurrenceSeries) -> int:
    """Extend concrete instances to the horizon. Idempotent; occurrences that
    hit a conflicting booking are skipped (left as gaps) rather than crashing."""
    rule = series.rrule  # naive local datetimes
    tz = ZoneInfo(series.timezone)

    new_horizon = _series_horizon_end(series)
    scan_start = datetime.combine(series.horizon_until, time.min)
    scan_end = datetime.combine(new_horizon + timedelta(days=1), time.min)

    existing = set(series.appointments.values_list("start_at", flat=True))
    created = 0
    for local_naive in rule.between(scan_start, scan_end, inc=True):
        start_at = local_naive.replace(tzinfo=tz).astimezone(UTC)
        if start_at in existing:
            continue
        try:
            with transaction.atomic():
                Appointment.objects.create(
                    org=series.org,
                    series=series,
                    client=series.client,
                    practitioner=series.practitioner,
                    mode=series.mode,
                    meeting_url=series.meeting_url,
                    start_at=start_at,
                    end_at=start_at + timedelta(minutes=series.duration_min),
                    duration_min=series.duration_min,
                )
            created += 1
        except IntegrityError:
            continue  # slot occupied by a conflicting booking — leave a gap
    series.horizon_until = new_horizon
    series.save(update_fields=["horizon_until"])
    return created


def fork_series(appointment: Appointment, *, request=None, actor=None) -> RecurrenceSeries:
    """"This and following": start a new series at this occurrence.

    Occurrences from here on are re-created under the new series with their
    statuses preserved (a canceled occurrence stays canceled — no
    resurrections). The old series keeps its earlier occurrences.
    """
    series = appointment.series
    if series is None:
        raise SchedulingConflict("This session is not part of a series.")

    tz = ZoneInfo(series.timezone)
    cutoff_local = appointment.start_at.astimezone(tz).replace(tzinfo=None)
    lines = series.rule_text.splitlines()
    lines[0] = f"DTSTART:{cutoff_local.strftime('%Y%m%dT%H%M%S')}"

    with transaction.atomic():
        new_series = RecurrenceSeries.objects.create(
            org=series.org,
            client=series.client,
            practitioner=series.practitioner,
            mode=series.mode,
            meeting_url=series.meeting_url,
            duration_min=series.duration_min,
            rule_text="\n".join(lines),
            timezone=series.timezone,
            horizon_until=series.horizon_until,
        )
        old_rows = list(
            series.appointments.filter(start_at__gte=appointment.start_at).order_by("start_at")
        )
        snapshot = [
            (
                a.start_at,
                a.status,
                a.cancel_reason,
                a.canceled_at,
                a.canceled_by_id,
                a.meeting_url,
                a.logistics_note,
                list(
                    a.resource_bookings.filter(is_active=True).values_list(
                        "resource_id", flat=True
                    )
                ),
            )
            for a in old_rows
        ]
        series.appointments.filter(start_at__gte=appointment.start_at).delete()
        for start_at, st, reason, canceled_at, canceled_by, url, note, resource_ids in snapshot:
            new_appointment = Appointment.objects.create(
                org=series.org,
                series=new_series,
                client=series.client,
                practitioner=series.practitioner,
                mode=series.mode,
                meeting_url=url,
                start_at=start_at,
                end_at=start_at + timedelta(minutes=series.duration_min),
                duration_min=series.duration_min,
                status=st,
                cancel_reason=reason,
                canceled_at=canceled_at,
                canceled_by_id=canceled_by,
                logistics_note=note,
                buffered_start=start_at - timedelta(minutes=settings.SCHEDULING_BUFFER_BEFORE_MIN),
                buffered_end=start_at
                + timedelta(minutes=series.duration_min + settings.SCHEDULING_BUFFER_AFTER_MIN),
            )
            for resource_id in resource_ids:
                AppointmentResource.objects.create(
                    appointment=new_appointment,
                    resource_id=resource_id,
                    is_active=st in [s.value for s in ACTIVE_STATUSES],
                    buffered_start=new_appointment.buffered_start,
                    buffered_end=new_appointment.buffered_end,
                )
        audit(
            Action.SERIES_FORKED,
            request=request,
            actor=actor or appointment.practitioner,
            org=series.org,
            entity_type="series",
            entity_id=new_series.pk,
        )
    return new_series
