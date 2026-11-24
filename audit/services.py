"""The one write path for audit entries.

Call audit() inside the same transaction as the action it describes (plan §3),
so nothing happens unaudited. Auth event receivers (signals) guard with
try/except — an audit hiccup must never block a login — but in-action audits
propagate normally.
"""

from __future__ import annotations

from .models import Action, AuditLog


def client_ip(request) -> str | None:
    """Original client IP, respecting one proxy hop (nginx sets X-Forwarded-For)."""
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def audit(
    action: Action,
    *,
    request=None,
    actor=None,
    org=None,
    entity_type: str = "",
    entity_id: str = "",
) -> AuditLog:
    """Write one audit row. Metadata only — never pass PHI into the arguments."""
    user_agent = ""
    ip = None
    if request is not None:
        user_agent = request.headers.get("User-Agent", "")[:255]
        ip = client_ip(request)

    if org is None and actor is not None and getattr(actor, "is_authenticated", False):
        profile = getattr(actor, "staff_profile", None)
        if profile is not None:
            org = profile.org

    return AuditLog.objects.create(
        org=org,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id or "")[:64],
        ip=ip,
        user_agent=user_agent,
    )
