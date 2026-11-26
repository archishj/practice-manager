"""Register the nightly reconciliation job with django-q2."""

from django.db import migrations


def create_schedule(apps, schema_editor):
    Schedule = apps.get_model("django_q", "Schedule")
    Schedule.objects.get_or_create(
        name="google-calendar-nightly-reconcile",
        defaults={
            "func": "google_sync.jobs.nightly_reconcile",
            "schedule_type": "C",
            "cron": "45 4 * * *",
            "repeats": -1,
        },
    )


def remove_schedule(apps, schema_editor):
    Schedule = apps.get_model("django_q", "Schedule")
    Schedule.objects.filter(name="google-calendar-nightly-reconcile").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("google_sync", "0001_initial"),
        ("django_q", "0019_alter_task_options_alter_ormq_key_alter_ormq_lock_and_more"),
    ]

    operations = [
        migrations.RunPython(create_schedule, remove_schedule),
    ]
