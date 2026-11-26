"""Value-level envelope encryption (Phase 3.5) — same KeyProvider seam as
session notes (plan §3): tokens at rest are ciphertext + an opaque key
reference; a raw DB dump alone reveals nothing.

Format: nonce(12 bytes) + AES-GCM ciphertext, keyed by a data key resolved
through the configured KeyProvider (local keystore now, KMS at AWS time).
"""

from __future__ import annotations

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core.crypto import get_key_provider


def encrypt_value(value: str, key_ref: str | None = None) -> tuple[bytes, str]:
    """Encrypt a string. Returns (ciphertext, key_ref) — with an existing
    key_ref it reuses that data key (one key per connection, many values)."""
    provider = get_key_provider()
    if key_ref is None:
        key, key_ref = provider.new_data_key()
    else:
        key = provider.decrypt_data_key(key_ref)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, value.encode(), None)
    # AESGCM.encrypt does NOT include the nonce — store it ourselves
    return nonce + ciphertext, key_ref


def decrypt_value(ciphertext: bytes, key_ref: str) -> str:
    key = get_key_provider().decrypt_data_key(key_ref)
    return AESGCM(key).decrypt(bytes(ciphertext)[:12], bytes(ciphertext)[12:], None).decode()
