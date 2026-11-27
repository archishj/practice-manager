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

# Same isolation for the encryption keystore: Phase 4 note tests mint data
# keys, and those must never land in the repo's real .secrets/ keystore
# (which backs dev/production data). get_key_provider() caches one instance
# per process, so this import-time path is the one that counts.
KEY_FILE_PATH = Path(
    os.environ.get("PM_TEST_KEY_FILE") or tempfile.mkdtemp(prefix="pm-test-keys-")
) / "keyprovider.json"

# Tests log in many times per minute; the production anon throttle is for
# brute-force protection, not for the suite.
REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # noqa: F405  (inherited from base via dev)
    "DEFAULT_THROTTLE_RATES": {"anon": "10000/min", "user": "10000/min"},
}
