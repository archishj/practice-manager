"""Google Calendar routes (mounted under /api/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("google/status/", views.StatusView.as_view(), name="google-status"),
    path("google/connect/", views.ConnectView.as_view(), name="google-connect"),
    path("google/callback/", views.CallbackView.as_view(), name="google-callback"),
    path("google/disconnect/", views.DisconnectView.as_view(), name="google-disconnect"),
    path("google/settings/", views.SettingsView.as_view(), name="google-settings"),
    path("google/busy/", views.BusyView.as_view(), name="google-busy"),
]
