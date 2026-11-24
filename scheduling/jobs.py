"""Background jobs (django-q2). The worker runs `manage.py qcluster`."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def materialize_all_series() -> int:
    """Daily safety net: extend every recurring series to the horizon.

    Series are also materialized on creation, so this only heals gaps
    (long-running stacks, clock changes, creations that were skipped).
    """
    from .models import RecurrenceSeries
    from .services import materialize_series

    total = 0
    for series in RecurrenceSeries.objects.all():
        total += materialize_series(series)
    if total:
        logger.info("materialized %d recurring appointments", total)
    return total
