"""One-command setup for the live database.

Usage (inside Docker):
    docker compose exec web python manage.py setup_live

Reads OWNER_USERNAME and OWNER_PASSWORD from the environment (.env) as
defaults. CLI flags override. If no password is provided, one is generated
and printed to the terminal (shown once).

Idempotent — safe to re-run; existing data is untouched.
"""

from __future__ import annotations

import os
import secrets
import string

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from core.models import Organization

User = get_user_model()


class Command(BaseCommand):
    help = "Set up the live database: organization, owner account, demo rooms. Idempotent."

    def add_arguments(self, parser):
        parser.add_argument(
            "--username", default="", help="Owner username (default: OWNER_USERNAME env or 'owner')"
        )
        parser.add_argument(
            "--password", default="", help="Owner password (default: OWNER_PASSWORD env or auto-generate)"
        )
        parser.add_argument(
            "--org-name", default="My Practice", help="Name of your practice"
        )
        parser.add_argument(
            "--timezone", default="Asia/Kolkata", help="Practice timezone (IANA name)"
        )

    def handle(self, *args, **options) -> None:
        org_name = options["org_name"]
        timezone = options["timezone"]

        # Resolve username and password: CLI flag > .env > defaults
        username = (
            options["username"]
            or os.environ.get("OWNER_USERNAME", "")
            or "owner"
        ).strip()
        password = (
            options["password"]
            or os.environ.get("OWNER_PASSWORD", "")
            or ""
        ).strip()

        # 1. Organization
        org, org_created = Organization.objects.get_or_create(
            name=org_name,
            defaults={"default_timezone": timezone, "currency": "INR"},
        )
        state = "created" if org_created else "already exists"
        self.stdout.write(self.style.SUCCESS(f"Organization: {state} — {org.name}"))

        # 2. Owner account
        owner, user_created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": f"{username}@practice.local",
                "first_name": "Owner",
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if user_created:
            if not password:
                password = self._generate_password()
                self.stdout.write(self.style.WARNING(
                    "No password provided — generated one (shown once, write it down):"
                ))
            owner.set_password(password)
            owner.save()
            self.stdout.write(self.style.SUCCESS("Owner account created"))
            self.stdout.write(self.style.SUCCESS(f"  Username: {username}"))
            self.stdout.write(self.style.SUCCESS(f"  Password: {password}"))
            self.stdout.write(self.style.WARNING(
                "  Change the password after first login if it was auto-generated."
            ))
        else:
            self.stdout.write(
                f"Owner account '{username}': already exists (password unchanged)"
            )

        # 3. Staff profile (role + timezone + org link)
        profile = owner.staff_profile
        profile.org = org
        profile.role = "OWNER"
        profile.timezone = timezone
        profile.save()
        self.stdout.write(self.style.SUCCESS(f"Owner profile: role=OWNER, tz={timezone}"))

        # 4. Demo rooms (idempotent)
        self._create_rooms(org)

        self.stdout.write(self.style.SUCCESS("\nSetup complete."))
        self.stdout.write(self.style.SUCCESS("  Open http://localhost:8080 and log in."))
        self.stdout.write(self.style.SUCCESS(
            "  First login will show a QR code — scan it with your authenticator app."
        ))

    def _generate_password(self) -> str:
        alphabet = string.ascii_letters + string.digits
        return "".join(secrets.choice(alphabet) for _ in range(16))

    def _create_rooms(self, org) -> None:
        from resources.models import Resource

        created_count = 0
        for name in ["Consultation Room A", "Consultation Room B"]:
            _, created = Resource.objects.get_or_create(
                org=org, name=name, defaults={"type": "ROOM", "capacity": 1}
            )
            created_count += int(created)
        if created_count:
            self.stdout.write(self.style.SUCCESS(f"Rooms: created {created_count} demo rooms"))
        else:
            self.stdout.write("Rooms: already exist")
