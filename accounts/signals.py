"""Keep every User paired with a StaffProfile (the role/org carrier).

v1 convenience: a single practice exists, so new users attach to the first
organization; when the app becomes multi-tenant, org assignment moves into an
explicit invite flow — the profile shape does not change.
"""

from __future__ import annotations

from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from core.models import Organization

from .models import Role, StaffProfile


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def ensure_staff_profile(sender, instance, **kwargs) -> None:
    if getattr(instance, "_profile_created", False):
        return
    instance._profile_created = True
    org = Organization.objects.first()
    role = Role.OWNER if instance.is_superuser else Role.PRACTITIONER
    StaffProfile.objects.get_or_create(user=instance, defaults={"org": org, "role": role})
