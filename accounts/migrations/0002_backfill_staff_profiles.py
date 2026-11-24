"""Backfill: every existing User gets a StaffProfile.

The owner account was created in Phase 0, before the profile signal existed.
Superusers become OWNER; everyone else defaults to PRACTITIONER. New users get
their profile from the post_save signal — this migration only adopts the past.
"""

from django.db import migrations


def backfill(apps, schema_editor):
    User = apps.get_model("auth", "User")
    StaffProfile = apps.get_model("accounts", "StaffProfile")
    Organization = apps.get_model("core", "Organization")

    org = Organization.objects.first()
    for user in User.objects.all():
        if not StaffProfile.objects.filter(user=user).exists():
            StaffProfile.objects.create(
                user=user,
                org=org,
                role="OWNER" if user.is_superuser else "PRACTITIONER",
            )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
