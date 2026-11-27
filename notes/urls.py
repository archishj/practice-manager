"""Notes routes (mounted under /api/)."""

from django.urls import path

from . import views

urlpatterns = [
    path(
        "appointments/<int:pk>/note/",
        views.AppointmentNoteView.as_view(),
        name="appointment-note",
    ),
    path(
        "notes/<int:pk>/",
        views.NoteDetailView.as_view(),
        name="note-detail",
    ),
    path(
        "notes/<int:pk>/sign/",
        views.NoteSignView.as_view(),
        name="note-sign",
    ),
    path(
        "notes/<int:pk>/addenda/",
        views.NoteAddendumView.as_view(),
        name="note-addenda",
    ),
]
