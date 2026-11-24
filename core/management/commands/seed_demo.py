"""Seed synthetic development data (safe to re-run; plan §0/§3 rules).

Creates one demo organization and the owner account. Later phases extend this
command with their own fake entities (clients in Phase 2, appointments in
Phase 3, invoices in Phase 5) so dev/staging always has realistic — and
entirely fake — data to work with.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from core.models import Organization

DEV_PASSWORD = "practice-dev-1"


class Command(BaseCommand):
    help = "Seed the database with synthetic development data (idempotent)."

    def handle(self, *args, **options) -> None:
        org, org_created = Organization.objects.get_or_create(
            name="Demo Practice",
            defaults={"default_timezone": "America/New_York", "currency": "USD"},
        )
        org_state = "created" if org_created else "exists"
        self.stdout.write(self.style.SUCCESS(f"organization {org_state}: {org.name}"))

        User = get_user_model()
        owner, user_created = User.objects.get_or_create(
            username="owner",
            defaults={
                "email": "owner@practice.test",
                "first_name": "Avery",
                "last_name": "Quinn",
            },
        )
        if user_created:
            owner.is_staff = True
            owner.is_superuser = True
            owner.set_password(DEV_PASSWORD)
            owner.save()

        if user_created:
            self.stdout.write(
                self.style.SUCCESS(
                    f"owner user: created — username 'owner', password '{DEV_PASSWORD}' "
                    "(local dev only — change it before any real use)"
                )
            )
        else:
            self.stdout.write("owner user: exists (password untouched)")

        self.stdout.write(self.style.SUCCESS("seed complete — all data is synthetic/fake"))
