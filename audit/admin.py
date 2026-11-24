"""Read-only Django admin for the audit trail (plan §3: the log is evidence).

No adds, no edits, no deletes — even for superusers. Viewing is allowed so
the owner can inspect the trail without touching the database.
"""

from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "actor", "entity_type", "entity_id", "ip")
    list_filter = ("action",)
    date_hierarchy = "created_at"

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
