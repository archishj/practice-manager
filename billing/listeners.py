"""Event-bus handlers (plan §1 rule 4). Metadata only — never money values
or client names in logs (plan §3)."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def on_appointment_canceled(payload: dict) -> None:
    """A canceled session never cascades into billing (plan §2): invoices
    stay untouched and the UI surfaces a warning (has_canceled_sessions)
    where the owner decides keep / void / (credit, Phase 6)."""
    logger.info(
        "appointment canceled: billing notified appointment_id=%s client_id=%s",
        payload.get("appointment_id"),
        payload.get("client_id"),
    )
