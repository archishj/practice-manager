"""Background jobs (django-q2, run by the worker service)."""

from __future__ import annotations

import logging

from .services import reconcile_upcoming

logger = logging.getLogger(__name__)


def nightly_reconcile() -> int:
    """Heal mirror drift: re-push active appointments in the next 60 days."""
    count = reconcile_upcoming(days=60)
    if count:
        logger.info("google reconcile queued %d appointments", count)
    return count
