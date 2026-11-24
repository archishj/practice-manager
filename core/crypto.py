"""Pluggable key provider seam — envelope encryption for note content (plan §3).

Interface (used by the notes module in Phase 4):

    key, ref = provider.new_data_key()      # plaintext 32-byte data key + opaque reference
    key2 = provider.decrypt_data_key(ref)   # recover the plaintext key later

v1 ships ``LocalFileKeyProvider``: data keys are random 32 bytes, each stored
Fernet-encrypted in a local keystore file under .secrets/ (gitignored). A raw
dump of the database alone therefore never exposes clinical narratives — rows
hold ciphertext plus an opaque reference only.

At AWS deployment an ``AwsKmsKeyProvider`` implements the same interface with
KMS-wrapped data keys, selected purely via the ``KEY_PROVIDER`` setting.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import threading
from abc import ABC, abstractmethod
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


class KeyProvider(ABC):
    """Envelope-encryption seam shared by every provider implementation."""

    @abstractmethod
    def new_data_key(self) -> tuple[bytes, str]:
        """Return ``(plaintext_data_key, key_reference)``."""

    @abstractmethod
    def decrypt_data_key(self, key_reference: str) -> bytes:
        """Return the plaintext data key for a reference from ``new_data_key``."""


class LocalFileKeyProvider(KeyProvider):
    """Local provider backed by a Fernet-encrypted keystore JSON file."""

    def __init__(self, keystore_path: str | Path) -> None:
        self._path = Path(keystore_path)
        self._lock = threading.Lock()
        if self._path.exists():
            data = json.loads(self._path.read_text(encoding="utf-8"))
        else:
            data = {"master": Fernet.generate_key().decode(), "keys": {}}
            self._write_store(data)
        self._master: str = data["master"]
        self._fernet = Fernet(self._master.encode())
        self._keys: dict[str, str] = data["keys"]

    # -- internal ---------------------------------------------------------- #

    def _write_store(self, data: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(data), encoding="utf-8")
        try:  # best-effort on Windows
            self._path.chmod(0o600)
        except OSError:
            pass

    def _save(self) -> None:
        self._write_store({"master": self._master, "keys": self._keys})

    # -- KeyProvider ------------------------------------------------------- #

    def new_data_key(self) -> tuple[bytes, str]:
        data_key = os.urandom(32)
        reference = f"local:{secrets.token_hex(8)}"
        with self._lock:
            self._keys[reference] = self._fernet.encrypt(base64.b64encode(data_key)).decode()
            self._save()
        return data_key, reference

    def decrypt_data_key(self, key_reference: str) -> bytes:
        with self._lock:
            entry = self._keys[key_reference]  # KeyError for unknown references
        try:
            return base64.b64decode(self._fernet.decrypt(entry.encode()))
        except InvalidToken as exc:
            raise ValueError(f"cannot decrypt data key {key_reference!r}") from exc


_provider: KeyProvider | None = None


def get_key_provider() -> KeyProvider:
    """Return the configured provider (cached). Set via ``KEY_PROVIDER``."""
    global _provider
    if _provider is None:
        from django.conf import settings
        from django.utils.module_loading import import_string

        cls = import_string(settings.KEY_PROVIDER)
        if issubclass(cls, LocalFileKeyProvider):
            # Local provider takes its keystore path from settings
            _provider = cls(settings.KEY_FILE_PATH)
        else:
            # Cloud providers (KMS, later) configure themselves from settings/env
            _provider = cls()
    return _provider
