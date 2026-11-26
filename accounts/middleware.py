"""Session policy middleware (plan §3).

VerifiedApiMiddleware — the MFA gate: any authenticated /api/ caller outside
the auth endpoints must have completed TOTP this session. This is why
"MFA required on login" holds even for a stolen password: without the
authenticator there is simply nothing else the session can reach.

SessionTimeoutMiddleware — idle (~20 min) and absolute (~12 h) expiry.
Times are stored in the session itself, so they survive restarts.
"""

from __future__ import annotations

import time

from django.conf import settings
from django.http import JsonResponse

MFA_EXEMPT_API_PREFIXES = ("/api/auth/", "/api/health/", "/api/google/callback/")


class VerifiedApiMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        mfa_required = (
            path.startswith("/api/")
            and not path.startswith(MFA_EXEMPT_API_PREFIXES)
            and request.user.is_authenticated
            and not request.user.is_verified()
        )
        if mfa_required:
            return JsonResponse({"detail": "MFA verification required."}, status=403)
        return self.get_response(request)


class SessionTimeoutMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            now = time.time()
            session = request.session
            issued_at = session.get("issued_at")
            if issued_at is None:
                # Session predates this policy (e.g. issued before Phase 1) — adopt it
                session["issued_at"] = now
                session["last_activity"] = now
            else:
                idle_expired = (
                    now - session.get("last_activity", now) > settings.SESSION_IDLE_TIMEOUT
                )
                absolute_expired = now - issued_at > settings.SESSION_ABSOLUTE_TIMEOUT
                if idle_expired or absolute_expired:
                    session.flush()  # logs the user out
                    if request.path.startswith("/api/"):
                        return JsonResponse({"detail": "Session expired."}, status=401)
                    # Non-API (SPA shell): fall through; the SPA gets the 401
                    # on its next API call and shows the login page.
                else:
                    session["last_activity"] = now
        return self.get_response(request)
