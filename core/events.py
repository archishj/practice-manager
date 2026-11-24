"""Minimal in-process event bus (plan §1, decoupling rule 4).

Modules publish events instead of importing each other — e.g. scheduling
emits ``appointment.canceled`` and billing decides what warning to show,
without scheduling ever importing billing. Synchronous, in-process; errors
are logged, never propagated to the publisher.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

Handler = Callable[[dict[str, Any]], None]
_handlers: dict[str, list[Handler]] = {}


def subscribe(event: str, handler: Handler) -> None:
    _handlers.setdefault(event, []).append(handler)


def publish(event: str, **payload: Any) -> None:
    for handler in _handlers.get(event, []):
        try:
            handler(payload)
        except Exception:  # noqa: BLE001 - never break the publisher
            logger.exception("event handler failed event=%s", event)


def reset_for_tests() -> None:
    _handlers.clear()
