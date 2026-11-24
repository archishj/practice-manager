from django.contrib import admin

from .models import AvailabilityRule, Resource


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("name", "type", "org", "capacity", "requires_booking")
    list_filter = ("type",)


@admin.register(AvailabilityRule)
class AvailabilityRuleAdmin(admin.ModelAdmin):
    list_display = ("resource", "kind", "weekday", "start_time", "end_time", "note")
    list_filter = ("kind",)
