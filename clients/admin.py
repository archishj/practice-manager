"""Minimal admin exposure (owner-only back office, plan §3).

Clients are manageable here for data fixes; documents are READ-ONLY — file
operations go through the API where they are auth-gated and audited.
"""

from django.contrib import admin

from .models import Client, ClientDocument


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("display_name", "org", "phone", "upi_id", "default_currency", "archived_at")
    search_fields = ("first_name", "last_name", "phone", "email")
    list_filter = ("default_currency",)


@admin.register(ClientDocument)
class ClientDocumentAdmin(admin.ModelAdmin):
    list_display = ("original_filename", "client", "kind", "size", "uploaded_at")
    list_filter = ("kind",)

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
