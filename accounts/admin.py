"""Minimal Django admin exposure for staff profiles.

The admin is an owner-only operational tool (plan §3) — role changes for a
solo practice happen here or via the API later. PHI models get registered
phase-by-phase with guardrails, not wholesale.
"""

from django.contrib import admin

from .models import StaffProfile


@admin.register(StaffProfile)
class StaffProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "org", "timezone", "created_at")
    list_filter = ("role",)
    search_fields = ("user__username",)
