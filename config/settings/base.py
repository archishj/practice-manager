"""Base settings shared by every environment.

Privacy rules (plan §3):
- PHI must never appear in logs — we configure structured JSON logging of
  metadata only.
- PRIVATE_MEDIA_ROOT is never served by nginx/static; every file access goes
  through authenticated, audited views (see core.storages).
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

APP_VERSION = "0.1.0"

SECRET_KEY = os.environ.get("SECRET_KEY", "")
DEBUG = False
ALLOWED_HOSTS: list[str] = []

# --------------------------------------------------------------------------- #
# Applications
# --------------------------------------------------------------------------- #
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    "django_q",
    "django_otp",
    "django_otp.plugins.otp_totp",
    # Local modules (plan §2 layout)
    "core.apps.CoreConfig",
    "accounts.apps.AccountsConfig",
    "audit.apps.AuditConfig",
    "clients.apps.ClientsConfig",
    "resources.apps.ResourcesConfig",
    "scheduling.apps.SchedulingConfig",
    "notes.apps.NotesConfig",
    "billing.apps.BillingConfig",
    "library.apps.LibraryConfig",
    "google_sync.apps.GoogleSyncConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # django-otp: tracks MFA verification per session (request.user.is_verified())
    "django_otp.middleware.OTPMiddleware",
    # Accounts: MFA-gated API access + session timeout policy (plan §3)
    "accounts.middleware.VerifiedApiMiddleware",
    "accounts.middleware.SessionTimeoutMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --------------------------------------------------------------------------- #
# Database — Postgres only (exclusion constraints in later phases need it).
# All timestamps are timestamptz (USE_TZ=True); wall-clock semantics for
# recurrence are stored per-series in IANA zones (plan §2).
# --------------------------------------------------------------------------- #
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "practice"),
        "USER": os.environ.get("POSTGRES_USER", "practice"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "practice_dev_password"),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Auth policy (plan §3) ------------------------------------------------ #
# Argon2id first (plan §3); the rest remain so existing hashes stay valid.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]
SESSION_COOKIE_AGE = 60 * 60 * 12  # absolute cap; enforced by SessionTimeoutMiddleware
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_IDLE_TIMEOUT = 20 * 60  # ~20 min idle (plan §3)
SESSION_ABSOLUTE_TIMEOUT = 12 * 60 * 60  # ~12 h absolute (plan §3)
OTP_TOTP_ISSUER = "Practice Manager"

# --- Scheduling (plan §2/§4 Phase 3) --------------------------------------- #
# Buffers are stored as shadow columns (buffered_start/end) and enforced by
# the exclusion constraints. Org-configurable in Phase 7; module defaults now.
SCHEDULING_BUFFER_BEFORE_MIN = 0
SCHEDULING_BUFFER_AFTER_MIN = 10
# How far ahead recurring series are materialized into concrete appointments
RECURRENCE_HORIZON_MONTHS = 6

# --- Google Calendar (Phase 3.5: one-way push + busy overlay) -------------- #
# Set these in .env after creating your OAuth client (see README). Empty
# means the feature shows its "not configured" guidance instead of erroring.
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REDIRECT_URI = os.environ.get(
    "GOOGLE_REDIRECT_URI", "http://localhost:8080/api/google/callback/"
)

X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True

# --------------------------------------------------------------------------- #
# Static files — Whitenoise serves Django static + the built SPA in all envs.
# --------------------------------------------------------------------------- #
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
_WEB_DIST = BASE_DIR / "apps" / "web" / "dist"
if _WEB_DIST.exists():
    STATICFILES_DIRS = [_WEB_DIST]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

# --------------------------------------------------------------------------- #
# PHI file storage seam (plan §2/§3): local private dir now,
# S3 + SSE-KMS via django-storages at AWS time. Never statically served.
# --------------------------------------------------------------------------- #
PRIVATE_MEDIA_ROOT = Path(os.environ.get("PRIVATE_MEDIA_ROOT") or (BASE_DIR / "media_private"))

# --------------------------------------------------------------------------- #
# Key provider seam (plan §3 Encryption): LocalFileKeyProvider now,
# AwsKmsKeyProvider later — selected by dotted path.
# --------------------------------------------------------------------------- #
KEY_PROVIDER = os.environ.get("KEY_PROVIDER", "core.crypto.LocalFileKeyProvider")
KEY_FILE_PATH = Path(
    os.environ.get("KEY_FILE_PATH") or (BASE_DIR / ".secrets" / "keyprovider.json")
)

# --------------------------------------------------------------------------- #
# REST API defaults — secure by default; /api/health/ opts out explicitly.
# --------------------------------------------------------------------------- #
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {"anon": "30/min", "user": "600/min"},
}

# --------------------------------------------------------------------------- #
# django-q2 — ORM broker (no Redis). Workers: python manage.py qcluster
# --------------------------------------------------------------------------- #
Q_CLUSTER = {
    "orm": "default",  # ORM broker (no Redis) — lowercase key is the one django-q2 reads
    "workers": 1,
    "timeout": 90,
    "retry": 360,
    "poll": 5,
    "catch_up": False,
}

# --------------------------------------------------------------------------- #
# Logging — structured JSON, metadata only. Never log request bodies or PHI.
# --------------------------------------------------------------------------- #
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "core.logging.JsonFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
}
