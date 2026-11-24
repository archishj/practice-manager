"""Resource routes (mounted under /api/)."""

from django.urls import path

from . import views

urlpatterns = [
    path("resources/", views.ResourceListCreateView.as_view(), name="resource-list"),
    path("resources/<int:pk>/", views.ResourceDetailView.as_view(), name="resource-detail"),
    path(
        "resources/<int:resource_pk>/rules/",
        views.RuleListCreateView.as_view(),
        name="resource-rules",
    ),
    path(
        "resources/<int:resource_pk>/rules/<int:pk>/",
        views.RuleDeleteView.as_view(),
        name="resource-rule-delete",
    ),
]
