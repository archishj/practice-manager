"""Client routes (mounted under /api/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("clients/", views.ClientListCreateView.as_view(), name="client-list"),
    path("clients/<int:pk>/", views.ClientDetailView.as_view(), name="client-detail"),
    path("clients/<int:pk>/archive/", views.ClientArchiveView.as_view(), name="client-archive"),
    path(
        "clients/<int:pk>/unarchive/",
        views.ClientUnarchiveView.as_view(),
        name="client-unarchive",
    ),
    path(
        "clients/<int:client_pk>/documents/",
        views.DocumentListCreateView.as_view(),
        name="client-documents",
    ),
    path(
        "clients/<int:client_pk>/documents/<int:pk>/download/",
        views.DocumentDownloadView.as_view(),
        name="client-document-download",
    ),
]
