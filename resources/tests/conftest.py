"""Fixtures shared with the resources tests (verified staff sessions)."""

from __future__ import annotations

from accounts.tests.conftest import verified_client  # noqa: F401
from scheduling.tests.conftest import (  # noqa: F401
    frontdesk,
    org,
    practitioner,
)
