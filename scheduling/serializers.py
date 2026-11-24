"""Appointment serializers. The read serializer computes calendar display
fields (room, room_pending) from prefetched booking rows — no N+1."""

from __future__ import annotations

from rest_framework import serializers

from .models import Appointment, SessionMode


def _active_booking(appointment):
    for row in appointment.resource_bookings.all():
        if row.is_active:
            return row
    return None


class AppointmentSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.display_name", read_only=True)
    practitioner_name = serializers.CharField(
        source="practitioner.username", read_only=True
    )
    room = serializers.SerializerMethodField()
    room_pending = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = (
            "id",
            "client_id",
            "client_name",
            "practitioner_id",
            "practitioner_name",
            "mode",
            "meeting_url",
            "start_at",
            "end_at",
            "duration_min",
            "status",
            "cancel_reason",
            "room",
            "room_pending",
            "series_id",
            "logistics_note",
            "version",
            "created_at",
        )

    def get_room(self, obj):
        row = _active_booking(obj)
        if row is None:
            return None
        return {"id": row.resource_id, "name": row.resource.name}

    def get_room_pending(self, obj) -> bool:
        return obj.mode == SessionMode.OFFLINE and _active_booking(obj) is None


class RecurrenceSpecSerializer(serializers.Serializer):
    byweekday = serializers.ListField(
        child=serializers.IntegerField(min_value=0, max_value=6), allow_empty=False
    )
    interval = serializers.IntegerField(min_value=1, max_value=8, required=False, default=1)
    until = serializers.DateField(required=False, allow_null=True, default=None)
    count = serializers.IntegerField(min_value=1, max_value=200, required=False, default=26)

    def validate(self, data):
        if data["until"] and data["count"]:
            raise serializers.ValidationError("Use either until or count, not both.")
        if len(set(data["byweekday"])) != len(data["byweekday"]):
            raise serializers.ValidationError("Duplicate weekdays.")
        return data


class CreateAppointmentSerializer(serializers.Serializer):
    client_id = serializers.IntegerField()
    practitioner_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    mode = serializers.ChoiceField(choices=SessionMode.choices, default=SessionMode.OFFLINE)
    start_at = serializers.DateTimeField()
    duration_min = serializers.IntegerField(min_value=10, max_value=480)
    meeting_url = serializers.URLField(required=False, allow_blank=True, default="")
    room_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    recurrence = RecurrenceSpecSerializer(required=False, allow_null=True, default=None)


class RescheduleSerializer(serializers.Serializer):
    start_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    duration_min = serializers.IntegerField(
        required=False, allow_null=True, min_value=10, max_value=480, default=None
    )
    mode = serializers.ChoiceField(
        choices=SessionMode.choices, required=False, allow_null=True, default=None
    )
    meeting_url = serializers.CharField(required=False, allow_blank=True, default="")
    logistics_note = serializers.CharField(required=False, allow_blank=True, default="")


class RoomAssignSerializer(serializers.Serializer):
    room_id = serializers.IntegerField(required=False, allow_null=True, default=None)


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=255)
