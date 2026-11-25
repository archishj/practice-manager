"""Scheduling routes (mounted under /api/)."""

from django.urls import path

from . import views

urlpatterns = [
    path(
        "appointments/",
        views.AppointmentListCreateView.as_view(),
        name="appointment-list",
    ),
    path(
        "appointments/room-needed/",
        views.RoomNeededView.as_view(),
        name="appointments-room-needed",
    ),
    path(
        "appointments/<int:pk>/",
        views.AppointmentDetailView.as_view(),
        name="appointment-detail",
    ),
    path(
        "appointments/<int:pk>/confirm/",
        views.ConfirmView.as_view(),
        name="appointment-confirm",
    ),
    path(
        "appointments/<int:pk>/complete/",
        views.CompleteView.as_view(),
        name="appointment-complete",
    ),
    path(
        "appointments/<int:pk>/no-show/",
        views.NoShowView.as_view(),
        name="appointment-no-show",
    ),
    path(
        "appointments/<int:pk>/cancel/",
        views.CancelView.as_view(),
        name="appointment-cancel",
    ),
    path(
        "appointments/<int:pk>/reopen/",
        views.ReopenView.as_view(),
        name="appointment-reopen",
    ),
    path(
        "appointments/<int:pk>/room/",
        views.RoomView.as_view(),
        name="appointment-room",
    ),
    path(
        "appointments/<int:pk>/series/fork/",
        views.ForkView.as_view(),
        name="appointment-fork",
    ),
]
