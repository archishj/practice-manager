"""Auth events → audit log, via Django's auth signals.

Every successful login, failed login, and logout is recorded with actor,
IP, and user agent — the trail starts the moment someone knocks.
"""

from __future__ import annotations

import logging

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from .models import Action
from .services import audit

logger = logging.getLogger(__name__)


def _safe(fn):
    """An audit failure must never break the auth flow — log and continue."""
    def wrapper(*args, **kwargs):
        try:
            fn(*args, **kwargs)
        except Exception:  # noqa: BLE001
            logger.exception("audit write failed for auth event")
    return wrapper


@receiver(user_logged_in)
@_safe
def on_login(sender, request, user, **kwargs):
    audit(
        Action.USER_LOGIN_SUCCESS,
        request=request,
        actor=user,
        entity_type="user",
        entity_id=user.username,
    )


@receiver(user_logged_out)
@_safe
def on_logout(sender, request, user, **kwargs):
    username = getattr(user, "username", "")
    authenticated = getattr(user, "is_authenticated", False)
    audit(
        Action.USER_LOGOUT,
        request=request,
        actor=user if authenticated else None,
        entity_type="user",
        entity_id=username,
    )


@receiver(user_login_failed)
@_safe
def on_login_failed(sender, credentials, request, **kwargs):
    # No actor yet — the username they attempted is the evidence we keep
    audit(
        Action.USER_LOGIN_FAILED,
        request=request,
        entity_type="user",
        entity_id=credentials.get("username", ""),
    )
