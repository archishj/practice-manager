from django.contrib import admin

from .models import Appointment, AppointmentResource, RecurrenceSeries


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("client", "start_at", "mode", "status", "practitioner")
    list_filter = ("status", "mode")
    date_hierarchy = "start_at"
    search_fields = ("client__first_name", "client__last_name")


@admin.register(RecurrenceSeries)
class RecurrenceSeriesAdmin(admin.ModelAdmin):
    list_display = ("client", "mode", "timezone", "horizon_until", "created_at")


@admin.register(AppointmentResource)
class AppointmentResourceAdmin(admin.ModelAdmin):
    list_display = ("resource", "appointment", "is_active")
    list_filter = ("is_active",)
