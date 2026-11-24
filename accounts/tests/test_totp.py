"""Minimal RFC 6238 TOTP generator for tests (SHA-1, 6 digits, 30 s step).

Dependency-free and deterministic — the same algorithm every authenticator
app uses, so tests can produce codes the real devices would accept.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import struct
import time


def totp(secret_b32: str, at: float | None = None, digits: int = 6, period: int = 30) -> str:
    key = base64.b32decode(secret_b32.upper() + "=" * ((8 - len(secret_b32) % 8) % 8))
    counter = int((at if at is not None else time.time()) // period)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return str(code).zfill(digits)


def b32_from_hex(hex_key: str) -> str:
    return base64.b32encode(bytes.fromhex(hex_key)).decode()
