"""The RBAC policy engine — the single enforcement point (plan §3).

Every DRF view that needs role checks declares `required_action` and uses
`ActionPermission`. This module answers "may this ROLE perform this ACTION".
Object-level rules (e.g. a practitioner may read only their OWN notes) are
enforced at the object layer in Phase 4 — this file stays role-level only.

Matrix (plan §3):
| capability       | OWNER/ADMIN | PRACTITIONER | FRONT_DESK | BILLING | AUDITOR |
|------------------|-------------|--------------|------------|---------|---------|
| view schedule    | yes         | yes          | yes        | no      | read    |
| view client info | yes         | yes          | yes        | limited | read    |
| view note body   | break-glass | author       | no         | no      | no      |
| edit/sign notes  | yes         | yes          | no         | no      | no      |
| manage schedule  | yes         | yes          | yes        | no      | no      |
| billing/invoices| yes         | no           | no         | yes     | no      |
| manage staff     | yes         | no           | no         | no      | no      |
| view audit log   | yes         | no           | no         | no      | yes     |
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission

from core.models import Organization

from .models import Role

ROLE_ACTIONS: dict[str, frozenset[str]] = {
    Role.OWNER: frozenset({"*"}),
    Role.ADMIN: frozenset({"*"}),
    Role.PRACTITIONER: frozenset(
        {
            "clients.view",
            "clients.manage",
            "documents.view",
            "documents.manage",
            "resources.view",
            "resources.manage",
            "schedule.view",
            "schedule.manage",
            "notes.view",
            "notes.edit",
            "notes.sign",
            "library.view",
            "library.manage",
        }
    ),
    Role.FRONT_DESK: frozenset(
        {
            "clients.view",
            "schedule.view",
            "schedule.manage",
            "resources.view",
        }
    ),
    # billing.view_billing = the limited client contact view from the matrix
    Role.BILLING: frozenset({"clients.view_billing", "billing.view", "billing.manage"}),
    # notes.meta = the "meta only" note access from the matrix: an auditor may
    # confirm NOTE_* audit rows against note metadata but never sees content.
    Role.AUDITOR: frozenset({"schedule.view", "clients.view_profile", "audit.view", "notes.meta"}),
}


def get_staff_profile(user):
    """Return the StaffProfile for an authenticated user, or None.

    A reverse one-to-one raises RelatedObjectDoesNotExist (an AttributeError
    subclass) when the profile is missing, so getattr's default handles it.
    """
    if user is None or not user.is_authenticated:
        return None
    return getattr(user, "staff_profile", None)


def can(user, action: str) -> bool:
    """May this user (by role) perform this action? The only RBAC entry point."""
    profile = get_staff_profile(user)
    if profile is None:
        return False
    allowed = ROLE_ACTIONS.get(profile.role, frozenset())
    return "*" in allowed or action in allowed


class ActionPermission(BasePermission):
    """DRF permission wired to the policy engine.

    Deny-by-default: a view that forgets to declare `required_action` is not
    reachable — failing closed instead of open (plan §3 posture).
    """

    message = "You do not have permission to perform this action."

    def has_permission(self, request, view) -> bool:
        action = getattr(view, "required_action", None)
        if action is None:
            return False
        return can(request.user, action)


class MethodActionPermission(BasePermission):
    """Role checks per HTTP method. Views declare:

        required_actions = {"GET": ("clients.view", "clients.view_billing"),
                            "POST": ("clients.manage",)}

    Deny-by-default: a method without an entry is refused outright.
    """

    message = "You do not have permission to perform this action."

    def has_permission(self, request, view) -> bool:
        actions = getattr(view, "required_actions", {}).get(request.method)
        if not actions:
            return False
        return any(can(request.user, action) for action in actions)


def get_org(user):
    """Resolve the acting user's organization — from their profile, never from
    request input. v1 fallback: the single practice (multi-tenant later makes
    this strictly profile-based)."""
    profile = get_staff_profile(user)
    org = profile.org if profile else None
    if org is None:
        org = Organization.objects.first()
    return org
