"""Mirror scheduling changes to Google — via signals, so scheduling never
imports google_sync (plan §1 rule 4). Pushes are enqueued AFTER the
database transaction commits, and only when a connection exists."""

from __future__ import annotations

import logging

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django_q.tasks import async_task

from scheduling.models import Appointment, AppointmentResource

from .models import GoogleConnection

logger = logging.getLogger(__name__)


def _connected() -> bool:
    return GoogleConnection.objects.exists()


def _enqueue(function_path: str, *args) -> None:
    try:
        async_task(function_path, *args, timeout=300)
    except Exception:  # noqa: BLE001 — a queue hiccup must never break a save
        logger.exception("failed to enqueue google task %s", function_path)


@receiver(post_save, sender=Appointment)
def mirror_appointment_save(sender, instance: Appointment, **kwargs) -> None:
    if not _connected():
        return
    appointment_id = instance.pk
    transaction.on_commit(lambda: _enqueue("google_sync.services.push_appointment", appointment_id))


@receiver(post_delete, sender=Appointment)
def mirror_appointment_delete(sender, instance: Appointment, **kwargs) -> None:
    if not _connected():
        return
    appointment_id = instance.pk
    event_id = instance.google_event_id
    if event_id:
        transaction.on_commit(
            lambda: _enqueue("google_sync.services.delete_remote_event", appointment_id, event_id)
        )


@receiver(post_save, sender=AppointmentResource)
def mirror_room_change(sender, instance: AppointmentResource, **kwargs) -> None:
    """Room assignment changes the event's location — re-push."""
    if not _connected():
        return
    appointment_id = instance.appointment_id
    transaction.on_commit(lambda: _enqueue("google_sync.services.push_appointment", appointment_id))
