"""Resources: rooms (and later equipment) the practice books against (plan §2).

Availability semantics (enforced in scheduling.services.check_blackout):
- No rules at all → always available (the friendly default for a solo practice)
- Any WINDOW rules → available ONLY within their union
- BLACKOUT rules always subtract (holidays, maintenance)
- weekday: 0=Monday…6=Sunday; null = applies every day
- valid_from/valid_until: inclusive date bounds; null = unbounded
"""

from __future__ import annotations

from django.db import models

from core.models import Organization


class ResourceType(models.TextChoices):
    ROOM = "ROOM", "Room"
    EQUIPMENT = "EQUIPMENT", "Equipment"
    MATERIAL = "MATERIAL", "Material"


class Resource(models.Model):
    org = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="resources")
    type = models.CharField(max_length=20, choices=ResourceType.choices, default=ResourceType.ROOM)
    name = models.CharField(max_length=100)
    capacity = models.PositiveIntegerField(default=1)
    requires_booking = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["org", "name"], name="unique_org_resource_name"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_type_display()})"


class RuleKind(models.TextChoices):
    WINDOW = "WINDOW", "Available window"
    BLACKOUT = "BLACKOUT", "Blackout (unavailable)"


class AvailabilityRule(models.Model):
    resource = models.ForeignKey(
        Resource, on_delete=models.CASCADE, related_name="availability_rules"
    )
    kind = models.CharField(max_length=10, choices=RuleKind.choices, default=RuleKind.WINDOW)
    weekday = models.SmallIntegerField(null=True, blank=True)  # 0=Mon..6=Sun; null=every day
    start_time = models.TimeField()
    end_time = models.TimeField()
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["kind", "weekday", "start_time"]

    def __str__(self) -> str:
        return (
            f"{self.resource.name} {self.get_kind_display()} "
            f"{self.start_time:%H:%M}-{self.end_time:%H:%M}"
        )
