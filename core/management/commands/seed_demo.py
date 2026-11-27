"""Seed synthetic development data (safe to re-run; plan §0/§3 rules).

Creates one demo organization, the owner account, and a set of entirely
fake clients (Indian-practice flavored: UPI ids, INR rates, one USD client).
Later phases extend this command with their own fake entities (appointments
in Phase 3, invoices in Phase 5) so dev/staging always has realistic — and
entirely synthetic — data to work with.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from clients.models import Client, ClientUpiId
from core.models import Organization
from resources.models import AvailabilityRule, Resource, ResourceType, RuleKind
from scheduling.models import Appointment, AppointmentStatus, SessionMode
from scheduling.services import (
    create_appointment,
    create_series,
    transition_status,
)

User = get_user_model()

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

    def add_arguments(self, parser):
        parser.add_argument(
            "--with-appointments",
            action="store_true",
            help="Also seed fake appointments (dev only — never in production).",
        )
        parser.add_argument(
            "--with-notes",
            action="store_true",
            help="Also seed fake session notes on the seeded sessions "
            "(requires --with-appointments; dev only).",
        )

    def handle(self, *args, **options) -> None:
        org, org_created = Organization.objects.get_or_create(
            name="Demo Practice",
            defaults={"default_timezone": "Asia/Kolkata", "currency": "INR"},
        )
        if org.default_timezone == "America/New_York":
            # Stale default from the pre-India plan (Phase 0) — fix the demo org.
            org.default_timezone = "Asia/Kolkata"
            org.save(update_fields=["default_timezone"])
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

        # The owner's display timezone should match the practice
        if owner.staff_profile.timezone != org.default_timezone:
            owner.staff_profile.timezone = org.default_timezone
            owner.staff_profile.save(update_fields=["timezone"])

        clients_created = 0
        for first, last, phone, email, upi, currency, rate, c_email, c_text in FAKE_CLIENTS:
            client_obj, created = Client.objects.get_or_create(
                org=org,
                phone=phone,
                defaults={
                    "first_name": first,
                    "last_name": last,
                    "email": email,
                    "default_currency": currency,
                    "default_rate_minor": rate,
                    "consent_to_email": c_email,
                    "consent_to_text": c_text,
                },
            )
            if upi:
                ClientUpiId.objects.get_or_create(
                    client=client_obj, value=upi, defaults={"label": "Primary"}
                )
            clients_created += int(created)
        self.stdout.write(
            self.style.SUCCESS(
                f"clients: {clients_created} created, "
                f"{len(FAKE_CLIENTS) - clients_created} exist (all synthetic)"
            )
        )

        # Priya also pays from a work account — demonstrates multiple UPI ids
        priya = Client.objects.filter(org=org, phone="9820067890").first()
        if priya is not None:
            ClientUpiId.objects.get_or_create(
                client=priya, value="priya.work@okaxis", defaults={"label": "Work"}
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

        # Rooms (synthetic): Room A has configured hours; Room B is always free
        room_a, _ = Resource.objects.get_or_create(
            org=org, name="Consultation Room A", defaults={"type": ResourceType.ROOM}
        )
        room_b, _ = Resource.objects.get_or_create(
            org=org, name="Consultation Room B", defaults={"type": ResourceType.ROOM}
        )
        if not room_a.availability_rules.exists():
            for weekday in range(5):  # Mon-Fri 09:00-19:00
                AvailabilityRule.objects.create(
                    resource=room_a,
                    kind=RuleKind.WINDOW,
                    weekday=weekday,
                    start_time=time(9, 0),
                    end_time=time(19, 0),
                )
            AvailabilityRule.objects.create(
                resource=room_a,
                kind=RuleKind.BLACKOUT,
                weekday=None,
                start_time=time(0, 0),
                end_time=time(23, 59),
                valid_from=timezone.localdate() + timedelta(days=21),
                valid_until=timezone.localdate() + timedelta(days=21),
                note="Deep cleaning / maintenance",
            )

        # A realistic week of sessions — SKIPPED in production (plan §3:
        # PHI never leaves production; synthetic data is for dev only).
        # Re-enable by calling `manage.py seed_demo --with-appointments`.
        if options.get("with_appointments") and not Appointment.objects.exists():
            owner = User.objects.get(username="owner")
            tz = ZoneInfo(org.default_timezone)
            clients = {c.first_name: c for c in Client.objects.filter(org=org)}

            def ist_slot(days_ahead: int, hour: int, minute: int = 0):
                local = datetime.combine(
                    timezone.localdate() + timedelta(days=days_ahead), time(hour, minute)
                )
                return local.replace(tzinfo=tz).astimezone(UTC)

            next_tuesday = (1 - timezone.localdate().weekday()) % 7 or 7
            create_series(
                org=org,
                client=clients["Aarav"],
                practitioner=owner,
                mode=SessionMode.ONLINE,
                start_at=ist_slot(next_tuesday, 15, 0),
                duration_min=50,
                meeting_url="https://meet.google.com/demo-aarav-xyz",
                byweekday=[1],
                count=26,
            )
            priya = create_appointment(
                org=org,
                client=clients["Priya"],
                practitioner=owner,
                mode=SessionMode.OFFLINE,
                start_at=ist_slot(1, 11, 0),
                duration_min=50,
                room=room_b,
            )
            transition_status(priya, AppointmentStatus.CONFIRMED, actor=owner)
            create_appointment(
                org=org,
                client=clients["Rohan"],
                practitioner=owner,
                mode=SessionMode.OFFLINE,
                start_at=ist_slot(2, 12, 0),
                duration_min=60,
            )
            sneha = create_appointment(
                org=org,
                client=clients["Sneha"],
                practitioner=owner,
                mode=SessionMode.OFFLINE,
                start_at=ist_slot(-7, 16, 0),
                duration_min=50,
                room=room_b,  # Room B has no hours rules → past/weekend dates always book
            )
            transition_status(sneha, AppointmentStatus.COMPLETED, actor=owner)
            kabir = create_appointment(
                org=org,
                client=clients["Kabir"],
                practitioner=owner,
                mode=SessionMode.OFFLINE,
                start_at=ist_slot(-5, 15, 0),
                duration_min=50,
                room=room_b,
            )
            transition_status(
                kabir, AppointmentStatus.CANCELED, actor=owner, cancel_reason="Client unavailable"
            )
            jordan = create_appointment(
                org=org,
                client=clients["Jordan"],
                practitioner=owner,
                mode=SessionMode.OFFLINE,
                start_at=ist_slot(-3, 17, 0),
                duration_min=50,
            )
            transition_status(jordan, AppointmentStatus.NO_SHOW, actor=owner)
            self.stdout.write(
                self.style.SUCCESS("appointments: seeded a demo week + series (synthetic)")
            )
        else:
            self.stdout.write("appointments: exist, skipped")

        # Phase 4: session notes (synthetic) — a signed note WITH an addendum on
        # the completed session, plus an open draft. Requires the seeded week
        # (--with-appointments); idempotent once any note exists.
        if options.get("with_notes"):
            from notes.models import NoteTemplate, SessionNote
            from notes.services import add_addendum, create_note, sign_note

            if not Appointment.objects.exists():
                self.stdout.write("notes: skipped (no appointments — run --with-appointments)")
            elif SessionNote.objects.exists():
                self.stdout.write("notes: exist, skipped")
            else:
                def appt_for(first_name: str, status: str):
                    return Appointment.objects.filter(
                        org=org, client__first_name=first_name, status=status
                    ).first()

                sneha_appt = appt_for("Sneha", AppointmentStatus.COMPLETED)
                priya_appt = appt_for("Priya", AppointmentStatus.CONFIRMED)

                if sneha_appt is not None:
                    signed = create_note(
                        user=owner,
                        appointment=sneha_appt,
                        template=NoteTemplate.SOAP,
                        content='{"s": "Reports lower anxiety this week.", '
                        '"o": "Appeared engaged; full affect.", '
                        '"a": "Adjustive progress continues.", '
                        '"p": "Introduce breathing retraining next session."}',
                    )
                    sign_note(user=owner, note=signed)
                    add_addendum(
                        user=owner,
                        note=signed,
                        content="Correction: the session ran 60 minutes, not 50.",
                    )
                if priya_appt is not None:
                    create_note(
                        user=owner,
                        appointment=priya_appt,
                        template=NoteTemplate.FREEFORM,
                        content="Draft — to be filled in after the session.",
                    )
                self.stdout.write(
                    self.style.SUCCESS(
                        f"notes: seeded ({sum(1 for _ in SessionNote.objects.all())} "
                        "synthetic — one signed with an addendum, one draft)"
                    )
                )
        else:
            self.stdout.write("notes: skipped (use --with-notes)")

        self.stdout.write(self.style.SUCCESS("seed complete — all data is synthetic/fake"))
