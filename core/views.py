"""Plain Django views: health check and the SPA fallback.

Deliberately NOT DRF views: they carry no authentication/permission machinery,
and the health endpoint must answer unauthenticated for container checks.
"""

from __future__ import annotations

from django.conf import settings
from django.db import connection
from django.http import FileResponse, Http404, HttpResponse, JsonResponse


def health(request):
    """Liveness + DB readiness for container healthchecks."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        db = "ok"
        status = 200
    except Exception:  # noqa: BLE001 - report, don't crash, the health endpoint
        db = "error"
        status = 503
    return JsonResponse(
        {"status": "ok" if db == "ok" else "degraded", "db": db, "version": settings.APP_VERSION},
        status=status,
    )


def spa_fallback(request):
    """Serve the SPA shell for every non-API route.

    Paths that look like static files 404 loudly instead of being masked by
    the shell: a missing asset must never "succeed" with HTML (that failure
    mode produces a silently blank page — found the hard way in Phase 0
    verification, where the catch-all answered /assets/*.js with index.html).
    """
    if "." in request.path.rsplit("/", 1)[-1]:
        raise Http404("Not an application route")

    index = settings.BASE_DIR / "apps" / "web" / "dist" / "index.html"
    if index.exists():
        return FileResponse(index.open("rb"), content_type="text/html")
    hint = (
        "<!doctype html><html><head><title>Practice Manager</title></head>"
        "<body style='font-family:system-ui;max-width:40rem;margin:4rem auto;line-height:1.6'>"
        "<h1>Practice Manager API is running</h1>"
        "<p>The web app has not been built yet. Run <code>npm install &amp;&amp; "
        "npm run build</code> inside <code>apps/web</code>, or use the Vite dev "
        "server (<code>npm run dev</code> &rarr; http://localhost:5173).</p>"
        "</body></html>"
    )
    return HttpResponse(hint, content_type="text/html")
