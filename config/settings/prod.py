"""Production settings — used by the Docker image and, later, AWS.

Fail-safe posture: if these settings load without an explicit, real SECRET_KEY
the process refuses to start rather than silently running with a dev key.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403

DEBUG = False

ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [
    o for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()
]

_INSECURE_KEYS = {"", "dev-only-insecure-key", "change-me-in-real-use"}
if SECRET_KEY in _INSECURE_KEYS and os.environ.get("ALLOW_INSECURE_SECRET_KEY") != "1":  # noqa: F405
    raise ImproperlyConfigured(
        "SECRET_KEY is missing or a known dev placeholder. Generate one with: "
        'python -c "import secrets; print(secrets.token_urlsafe(64))"'
    )

# TLS/HSTS posture — enabled when running behind HTTPS (plan §3).
if os.environ.get("SECURE_SSL_REDIRECT") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_REFERRER_POLICY = "same-origin"
