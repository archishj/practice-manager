"""Seed synthetic development data (safe to re-run; plan §0/§3 rules).

Creates one demo organization, the owner account, and a set of entirely
fake clients (Indian-practice flavored: UPI ids, INR rates, one USD client).
Later phases extend this command with their own fake entities (appointments
in Phase 3, invoices in Phase 5) so dev/staging always has realistic — and
entirely synthetic — data to work with.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from clients.models import Client
from core.models import Organization

DEV_PASSWORD = "practice-dev-1"

# first, last, phone, email, upi_id, currency, default_rate_minor, consent_email, consent_text
FAKE_CLIENTS = [
    ("Aarav", "Sharma", "9810012345", "aarav.sharma@example.test",
     "aarav@okhdfcbank", "INR", 150000, True, True),
    ("Priya", "Patel", "9820067890", "priya.patel@example.test",
     "priya@okicici", "INR", 150000, True, False),
    ("Rohan", "Mehta", "9845011234", "rohan.mehta@example.test",
     "rohan@oksbi", "INR", 120000, False, False),
    ("Sneha", "Iyer", "9900123456", "sneha.iyer@example.test",
     "", "INR", 150000, True, True),
    ("Kabir", "Singh", "9876543210", "kabir.singh@example.test",
     "kabir@okaxis", "INR", None, False, False),
    ("Jordan", "Lee", "+15551234567", "jordan.lee@example.test",
     "", "USD", 12000, True, False),
]


class Command(BaseCommand):
    help = "Seed the database with synthetic development data (idempotent)."

    def handle(self, *args, **options) -> None:
        org, org_created = Organization.objects.get_or_create(
            name="Demo Practice",
            defaults={"default_timezone": "Asia/Kolkata", "currency": "INR"},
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
            self.stdout.write(
                self.style.SUCCESS(
                    f"owner user: created — username 'owner', password '{DEV_PASSWORD}' "
                    "(local dev only — change it before any real use)"
                )
            )
        else:
            self.stdout.write("owner user: exists (password untouched)")

        clients_created = 0
        for first, last, phone, email, upi, currency, rate, c_email, c_text in FAKE_CLIENTS:
            _, created = Client.objects.get_or_create(
                org=org,
                phone=phone,
                defaults={
                    "first_name": first,
                    "last_name": last,
                    "email": email,
                    "upi_id": upi,
                    "default_currency": currency,
                    "default_rate_minor": rate,
                    "consent_to_email": c_email,
                    "consent_to_text": c_text,
                },
            )
            clients_created += int(created)
        self.stdout.write(
            self.style.SUCCESS(
                f"clients: {clients_created} created, "
                f"{len(FAKE_CLIENTS) - clients_created} exist (all synthetic)"
            )
        )

        # One archived client so the Active/Archived toggle has something to show
        archived, _ = Client.objects.get_or_create(
            org=org,
            phone="9700000000",
            defaults={
                "first_name": "Vikram",
                "last_name": "Rao",
                "email": "vikram.rao@example.test",
            },
        )
        if archived.archived_at is None:
            archived.archived_at = timezone.now()
            archived.save(update_fields=["archived_at"])

        self.stdout.write(self.style.SUCCESS("seed complete — all data is synthetic/fake"))
