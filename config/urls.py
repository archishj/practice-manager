"""URL configuration — API under /api/, Django admin, SPA fallback for the rest."""

from django.contrib import admin
from django.urls import include, path, re_path

from core import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", views.health, name="health"),
    path("api/", include("accounts.urls")),
    path("api/", include("clients.urls")),
    path("api/", include("resources.urls")),
    path("api/", include("scheduling.urls")),
    path("api/", include("notes.urls")),
    path("api/", include("billing.urls")),
    path("api/", include("library.urls")),
    path("api/", include("google_sync.urls")),
    # Everything else serves the built SPA (or a build-hint page).
    # /api/ and /static/ are deliberately excluded so unknown API routes 404
    # and static assets resolve normally. media_private/ has no route at all.
    re_path(
        r"^(?!api/|admin/|static/|django-q/|media_private/).*$",
        views.spa_fallback,
        name="spa-fallback",
    ),
]
