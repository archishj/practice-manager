"""Admin: read-only view of the connection — tokens are ciphertext by design
and are never editable here."""

from django.contrib import admin

from .models import GoogleConnection


@admin.register(GoogleConnection)
class GoogleConnectionAdmin(admin.ModelAdmin):
    list_display = ("google_email", "calendar_id", "use_initials", "connected_at", "last_synced_at")

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
