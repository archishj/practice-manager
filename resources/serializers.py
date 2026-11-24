"""Resource + availability-rule serializers."""

from __future__ import annotations

from rest_framework import serializers

from .models import AvailabilityRule, Resource, RuleKind


class AvailabilityRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = AvailabilityRule
        fields = (
            "id",
            "kind",
            "weekday",
            "start_time",
            "end_time",
            "valid_from",
            "valid_until",
            "note",
        )

    def validate(self, data):
        if data["start_time"] >= data["end_time"]:
            raise serializers.ValidationError("end_time must be after start_time.")
        if data.get("valid_from") and data.get("valid_until"):
            if data["valid_from"] > data["valid_until"]:
                raise serializers.ValidationError("valid_from must be before valid_until.")
        if data.get("kind") == RuleKind.BLACKOUT and not data.get("note"):
            # Blackouts are the ones you need to explain later
            raise serializers.ValidationError("Blackouts need a note (why is it unavailable?).")
        return data


class ResourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Resource
        fields = ("id", "type", "name", "capacity", "requires_booking", "created_at")
