"""Scheduling: appointments, rooms, recurrence (plan §2, Phase 3).

Enforcement model — the DB is the source of truth:
- practitioner overlap: ExclusionConstraint on Appointment (race-safe)
- room overlap: ExclusionConstraint on AppointmentResource, which denormalizes
  the appointment's buffered times; the service layer keeps them in sync in
  the same transaction
- ONLINE sessions book no room; OFFLINE sessions may exist without one
  (roomPending) — the room is assigned later and re-validated then.

btree_gist is required for exclusion on scalar columns (enabled in migration 0001).
"""

from __future__ import annotations

from datetime import timedelta

from dateutil.rrule import rrulestr
from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields.ranges import RangeOperators
from django.db import models
from django.db.models import Q

from clients.models import Client
from core.models import Organization


class SessionMode(models.TextChoices):
    ONLINE = "ONLINE", "Online (telehealth)"
    OFFLINE = "OFFLINE", "In person"


class AppointmentStatus(models.TextChoices):
    SCHEDULED = "SCHEDULED", "Scheduled"
    CONFIRMED = "CONFIRMED", "Confirmed"
    COMPLETED = "COMPLETED", "Completed"
    CANCELED = "CANCELED", "Canceled"
    NO_SHOW = "NO_SHOW", "No-show"


ACTIVE_STATUSES = (AppointmentStatus.SCHEDULED, AppointmentStatus.CONFIRMED)


def buffered_range_expr():
    return models.Func("buffered_start", "buffered_end", function="tstzrange")


class Appointment(models.Model):
    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="appointments")
    series = models.ForeignKey(
        "RecurrenceSeries",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="appointments",
    )
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="appointments")
    practitioner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="appointments"
    )
    mode = models.CharField(
        max_length=10, choices=SessionMode.choices, default=SessionMode.OFFLINE
    )
    meeting_url = models.URLField(blank=True, default="")
    start_at = models.DateTimeField(db_index=True)
    end_at = models.DateTimeField()
    # shadow columns for the exclusion constraints (buffers folded in)
    buffered_start = models.DateTimeField(null=True, blank=True)
    buffered_end = models.DateTimeField(null=True, blank=True)
    duration_min = models.PositiveIntegerField()
    status = models.CharField(
        max_length=20,
        choices=AppointmentStatus.choices,
        default=AppointmentStatus.SCHEDULED,
        db_index=True,
    )
    cancel_reason = models.CharField(max_length=255, blank=True, default="")
    canceled_at = models.DateTimeField(null=True, blank=True)
    canceled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="canceled_appointments",
    )
    logistics_note = models.CharField(max_length=500, blank=True, default="")
    version = models.PositiveIntegerField(default=0)  # optimistic locking
    google_event_id = models.CharField(
        max_length=255, blank=True, default="", db_index=True
    )  # Phase 3.5: the mirrored Google Calendar event
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_at"]
        constraints = [
            ExclusionConstraint(
                name="no_practitioner_overlap",
                expressions=[
                    ("practitioner", RangeOperators.EQUAL),
                    (buffered_range_expr(), RangeOperators.OVERLAPS),
                ],
                condition=Q(status__in=[s.value for s in ACTIVE_STATUSES]),
            ),
        ]
        indexes = [
            models.Index(fields=["practitioner", "start_at"]),
            models.Index(fields=["status", "start_at"]),
            models.Index(fields=["client", "start_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.client} {self.start_at:%Y-%m-%d %H:%M} ({self.get_status_display()})"

    def save(self, *args, **kwargs):
        # Buffered shadow columns default from settings; the service layer
        # passes them explicitly on reschedules (and clears them so they
        # recompute from the new times).
        if self.buffered_start is None:
            self.buffered_start = self.start_at - timedelta(
                minutes=settings.SCHEDULING_BUFFER_BEFORE_MIN
            )
        if self.buffered_end is None:
            self.buffered_end = self.end_at + timedelta(
                minutes=settings.SCHEDULING_BUFFER_AFTER_MIN
            )
        super().save(*args, **kwargs)

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    @property
    def is_room_pending(self) -> bool:
        return self.mode == SessionMode.OFFLINE and not self.resource_bookings.filter(
            is_active=True
        ).exists()


class AppointmentResource(models.Model):
    """A room (later: equipment) held by an appointment.

    Buffered times are denormalized so the overlap constraint lives on this
    table; `is_active=False` frees the room (canceled/unassigned) while
    keeping the row for history.
    """

    appointment = models.ForeignKey(
        Appointment, on_delete=models.CASCADE, related_name="resource_bookings"
    )
    resource = models.ForeignKey(
        "resources.Resource", on_delete=models.PROTECT, related_name="bookings"
    )
    qty = models.PositiveIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    buffered_start = models.DateTimeField()
    buffered_end = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            ExclusionConstraint(
                name="no_room_overlap",
                expressions=[
                    ("resource", RangeOperators.EQUAL),
                    (models.Func("buffered_start", "buffered_end", function="tstzrange"),
                     RangeOperators.OVERLAPS),
                ],
                condition=Q(is_active=True),
            ),
            models.UniqueConstraint(
                fields=["appointment", "resource"], name="unique_appt_resource"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.resource.name} — {self.appointment}"


class RecurrenceSeries(models.Model):
    """A recurring booking rule; concrete Appointment instances are
    materialized from it (local wall time + IANA zone, so DST-safe)."""

    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="series")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="series")
    practitioner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="series"
    )
    mode = models.CharField(max_length=10, choices=SessionMode.choices, default=SessionMode.OFFLINE)
    meeting_url = models.URLField(blank=True, default="")
    duration_min = models.PositiveIntegerField()
    rule_text = models.TextField()  # full RFC-5545 rule incl. naive-local DTSTART
    timezone = models.CharField(max_length=64)  # IANA zone (org default)
    horizon_until = models.DateField()  # instances materialized through here
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.client} — {self.rule_text.splitlines()[-1]}"

    @property
    def rrule(self):
        return rrulestr(self.rule_text)
