"""Test-run settings: dev config plus an isolated media root per run.

Django caches the FileField storage instance, so per-test override_settings
cannot relocate PRIVATE_MEDIA_ROOT. Instead, tests run with this module and
get a fresh temp media root at import time — guaranteed to happen before
anything can touch storage, and guaranteed never to be the repo's
media_private/ directory (which may hold real dev data). Override via
PM_TEST_MEDIA_ROOT if a specific root is needed.
"""

import os
import tempfile
from pathlib import Path

from .dev import *  # noqa: F403

PRIVATE_MEDIA_ROOT = Path(
    os.environ.get("PM_TEST_MEDIA_ROOT") or tempfile.mkdtemp(prefix="pm-test-media-")
)

# Tests log in many times per minute; the production anon throttle is for
# brute-force protection, not for the suite.
REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # noqa: F405  (inherited from base via dev)
    "DEFAULT_THROTTLE_RATES": {"anon": "10000/min", "user": "10000/min"},
}
